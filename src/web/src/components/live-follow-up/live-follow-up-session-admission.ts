import {
  createLiveFollowUpSession,
  endLiveFollowUpSession,
  getLiveFollowUpOperationStatus,
  getLiveFollowUpOwner,
  registerGptLiveSession,
  LIVE_FOLLOW_UP_CAPACITY_ERROR_CODE,
  LiveFollowUpControlError,
  type LiveFollowUpOperationResult,
  type LiveFollowUpSession,
  type GptLiveSession,
  type LiveFollowUpSessionRequest,
} from '@/lib/live-voice-follow-up';

type PendingRequest = {
  shifuBid: string;
  outlineBid: string;
  requestBid: string;
  target: LiveFollowUpSessionRequest;
  startedAt: number;
};

const REQUEST_RETENTION_MS = 20 * 60_000;

// UUIDv7's timestamp makes old HTTP retries rejectable after Redis tombstones
// expire. Randomness is cryptographic; this ID is never a bearer credential.
export const createLiveFollowUpRequestBid = (timestamp: number): string => {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  let milliseconds = Math.floor(timestamp);
  for (let index = 5; index >= 0; index -= 1) {
    bytes[index] = milliseconds % 256;
    milliseconds = Math.floor(milliseconds / 256);
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x70;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, byte =>
    byte.toString(16).padStart(2, '0'),
  ).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
};

const controlFailure = (result: LiveFollowUpOperationResult) =>
  new LiveFollowUpControlError(
    result.error_code ?? 'admission_unavailable',
    result.retry_after_ms,
    result.capacity_scopes,
  );

const isLegacyCapacityRejection = (error: unknown) =>
  error instanceof Error &&
  'code' in error &&
  error.code === LIVE_FOLLOW_UP_CAPACITY_ERROR_CODE;

// A pending response and a lost response both require retiring this offer.
// A definitive refusal can also carry a pending error code, but it leaves
// the previous session available for ownership revalidation.
export class UnconfirmedGptOfferError extends LiveFollowUpControlError {
  constructor(status?: LiveFollowUpOperationResult) {
    super(
      status?.operation_status === 'pending' ? 'pending' : 'response_lost',
      status?.retry_after_ms,
    );
  }
}

// A lost SDP answer cannot be replayed. Release only the binding for
// this exact offer. The server still enforces its outstanding credential cap.
async function retireLostOffer(
  request: PendingRequest,
  status?: LiveFollowUpOperationResult,
) {
  const { shifuBid, outlineBid, target, requestBid } = request;
  const controller = new AbortController();
  const deadline = performance.now() + 15_000;
  const timer = setTimeout(() => controller.abort(), 15_000);
  try {
    while (!controller.signal.aborted && performance.now() < deadline) {
      status ??= await getLiveFollowUpOperationStatus(
        shifuBid,
        outlineBid,
        requestBid,
        target,
        controller.signal,
      ).catch(() => undefined);
      if (controller.signal.aborted || performance.now() >= deadline) return;
      if (status && status.request_bid !== requestBid) return;
      if (status?.error_code === 'admission_unavailable') status = undefined;
      if (status?.operation_status === 'issued') {
        if (
          !status.ownership_current ||
          !status.admission_revision ||
          !status.session_bid
        )
          return;
        try {
          await endLiveFollowUpSession(
            status.session_bid,
            'connection_error',
            controller.signal,
          );
          return;
        } catch {
          // Confirm the same owner again before retrying a lost End.
        }
      } else if (
        status &&
        status.operation_status !== 'pending' &&
        status.operation_status !== 'missing'
      )
        return;

      // A status lookup can overtake the original POST before Redis records it.
      // Keep following only that request, without sending another offer.
      const delay = Math.min(500, Math.max(100, status?.retry_after_ms ?? 500));
      await new Promise(resolve =>
        setTimeout(
          resolve,
          Math.min(delay, Math.max(0, deadline - performance.now())),
        ),
      );
      status = undefined;
    }
  } finally {
    clearTimeout(timer);
  }
}

/** Keeps only request identity across media teardown, never tokens or content. */
export class LiveFollowUpSessionAdmission {
  private lastRequest: PendingRequest | null = null;
  private gptAdmission: Promise<void> | undefined;
  private serial = 0;
  private clockOffsetMs = 0;

  constructor(
    private readonly onGptOfferPending?: (pending: boolean) => void,
  ) {}

  // The caller can fail immediately while later manual starts wait for the
  // original POST and any metadata-only retirement to settle.
  private async postGptOffer(
    request: PendingRequest,
    body: LiveFollowUpSessionRequest,
    deadline: number,
  ) {
    let release!: () => void;
    this.gptAdmission = new Promise<void>(resolve => {
      release = resolve;
    });
    this.onGptOfferPending?.(true);
    const complete = () => {
      this.gptAdmission = undefined;
      this.onGptOfferPending?.(false);
      release();
    };
    const controller = new AbortController();
    const timer = setTimeout(
      () => controller.abort(),
      Math.max(0, deadline - performance.now()),
    );
    let recovery: Promise<void> | undefined;
    try {
      const result = await createLiveFollowUpSession(
        request.shifuBid,
        request.outlineBid,
        body,
        controller.signal,
      ).catch((error: unknown) => {
        if (isLegacyCapacityRejection(error)) throw error;
        return undefined;
      });
      if (result && 'webrtc_answer' in result) return result;
      const status =
        result?.request_bid === request.requestBid &&
        !('ephemeral_token' in result)
          ? result
          : undefined;
      if (status?.operation_status === 'rejected') return status;

      recovery = retireLostOffer(request, status);
      throw new UnconfirmedGptOfferError(status);
    } finally {
      clearTimeout(timer);
      if (recovery) void recovery.then(complete, complete);
      else complete();
    }
  }

  // A registration retry carries identifiers only. An ambiguous reply can be
  // recovered without repeating the provider exchange or the student input.
  async register(session: GptLiveSession) {
    const request = this.lastRequest;
    const {
      session_bid: bid,
      request_bid: id,
      admission_revision: revision,
    } = session;
    if (!id || !revision || request?.requestBid !== id)
      throw new LiveFollowUpControlError('operation_conflict');
    const owns = (result?: LiveFollowUpOperationResult) =>
      result?.operation_status === 'issued' &&
      result.ownership_current &&
      result.session_bid === bid &&
      result.request_bid === id &&
      result.admission_revision === revision;
    const confirm = () => registerGptLiveSession(bid, id, revision);
    let result = await confirm().catch(() => undefined);
    if (!result || result.error_code === 'admission_unavailable') {
      result = await getLiveFollowUpOperationStatus(
        request.shifuBid,
        request.outlineBid,
        id,
        request.target,
      );
      if (owns(result) && result?.registration_status === 'pending') {
        result = await confirm();
      }
    }
    if (!owns(result) || result?.registration_status !== 'registered')
      throw new LiveFollowUpControlError('ownership_conflict');
  }

  create(
    shifuBid: string,
    outlineBid: string,
    payload: LiveFollowUpSessionRequest & { webrtc_offer: string },
    isCurrent: () => boolean,
    onReason?: (reason: 'user_start' | 'takeover') => void,
  ): Promise<GptLiveSession>;
  create(
    shifuBid: string,
    outlineBid: string,
    payload: LiveFollowUpSessionRequest,
    isCurrent: () => boolean,
    onReason?: (reason: 'user_start' | 'takeover') => void,
    allowTakeover?: boolean,
  ): Promise<LiveFollowUpSession>;
  async create(
    shifuBid: string,
    outlineBid: string,
    payload: LiveFollowUpSessionRequest,
    isCurrent: () => boolean,
    onReason?: (reason: 'user_start' | 'takeover') => void,
    allowTakeover = true,
  ): Promise<LiveFollowUpSession | GptLiveSession> {
    const serial = ++this.serial;
    const assertCurrent = () => {
      if (serial !== this.serial || !isCurrent()) {
        throw new DOMException(
          'Live follow-up request cancelled',
          'AbortError',
        );
      }
    };
    assertCurrent();
    if (this.gptAdmission) {
      await this.gptAdmission;
      assertCurrent();
    }
    const deadline = performance.now() + 20_000;
    let previous = this.lastRequest;
    // A lost legacy response cannot be looked up on an old server. Waiting out
    // the bounded operation retention also outlives every possible credential.
    if (
      previous &&
      performance.now() - previous.startedAt >= REQUEST_RETENTION_MS
    ) {
      previous = null;
      this.lastRequest = null;
    }
    const target: LiveFollowUpSessionRequest = {
      anchor_element_bid: payload.anchor_element_bid,
      preview_mode: payload.preview_mode,
      learning_mode: payload.learning_mode,
      surface: payload.surface,
    };
    // Server discovery survives refresh without keeping bearer credentials or
    // requiring the previous page to successfully send its lifecycle cleanup.
    let owner = await getLiveFollowUpOwner();
    assertCurrent();
    if (!owner) throw new LiveFollowUpControlError('admission_unavailable');
    // A stale panel cannot take over another current owner, even when the
    // deployment permits explicit replacement for renewal.
    const replacing = payload.operation === 'replace';
    if (
      replacing &&
      (!payload.webrtc_offer ||
        !payload.initial_question ||
        !payload.replace_session_bid ||
        !payload.expected_admission_revision ||
        owner.operation_status !== 'issued' ||
        owner.admission_revision !== payload.expected_admission_revision)
    )
      throw new LiveFollowUpControlError('ownership_conflict');
    if (
      !replacing &&
      allowTakeover &&
      (owner.operation_status === 'issued' ||
        owner.operation_status === 'pending')
    )
      throw new LiveFollowUpControlError('ownership_conflict');
    const observedRevision = owner.admission_revision;
    if (!allowTakeover && owner.rotation_enabled) {
      if (!previous) throw new LiveFollowUpControlError('ownership_conflict');
      const own = await getLiveFollowUpOperationStatus(
        previous.shifuBid,
        previous.outlineBid,
        previous.requestBid,
        previous.target,
      );
      assertCurrent();
      if (
        !own ||
        own.request_bid !== previous.requestBid ||
        !own.ownership_current ||
        own.admission_revision !== observedRevision
      ) {
        throw new LiveFollowUpControlError('ownership_conflict');
      }
    }
    onReason?.(
      !payload.webrtc_offer && owner.rotation_enabled && observedRevision
        ? 'takeover'
        : 'user_start',
    );
    while (owner.rotation_enabled && owner.operation_status === 'pending') {
      if (performance.now() + 500 >= deadline)
        throw new LiveFollowUpControlError('pending');
      await new Promise(resolve => setTimeout(resolve, 500));
      assertCurrent();
      owner = await getLiveFollowUpOwner();
      assertCurrent();
      if (!owner || owner.admission_revision !== observedRevision) {
        throw new LiveFollowUpControlError('ownership_conflict');
      }
    }
    if (owner.operation_status === 'rejected') {
      throw new LiveFollowUpControlError(
        owner.error_code ?? 'admission_unavailable',
        undefined,
        owner.capacity_scopes,
      );
    }
    if (replacing) {
      target.operation = 'replace';
      target.expected_admission_revision = payload.expected_admission_revision;
      target.replace_session_bid = payload.replace_session_bid;
    } else if (owner.rotation_enabled && !payload.webrtc_offer) {
      target.operation = 'takeover';
      target.expected_admission_revision = owner.admission_revision ?? '';
    } else if (previous && !payload.webrtc_offer) {
      const status = await getLiveFollowUpOperationStatus(
        previous.shifuBid,
        previous.outlineBid,
        previous.requestBid,
        previous.target,
      );
      assertCurrent();
      if (!status || status.request_bid !== previous.requestBid) {
        throw new LiveFollowUpControlError('admission_unavailable');
      }
      if (status.operation_status === 'rejected') {
        throw controlFailure(status);
      }
      if (status.operation_status === 'pending') {
        throw new LiveFollowUpControlError('pending', status.retry_after_ms);
      }
      if (status.operation_status === 'missing') {
        previous = null;
        this.lastRequest = null;
      } else if (
        status.ownership_current &&
        status.session_bid &&
        status.admission_revision
      ) {
        target.replace_session_bid = status.session_bid;
        target.expected_admission_revision = status.admission_revision;
      } else {
        throw new LiveFollowUpControlError('ownership_conflict');
      }
    }

    // A server-confirmed pre-mint clock rejection permits one correction. An
    // ambiguous HTTP failure never retries creation or replays learner input.
    for (let correction = 0; correction < 2; correction += 1) {
      assertCurrent();
      if (performance.now() >= deadline)
        throw new LiveFollowUpControlError('admission_unavailable');
      const requestBid = createLiveFollowUpRequestBid(
        Date.now() + this.clockOffsetMs,
      );
      const issuedAfter = performance.now();
      const request = {
        shifuBid,
        outlineBid,
        requestBid,
        target,
        startedAt: issuedAfter,
      };
      this.lastRequest = request;
      const body = {
        ...target,
        ...(payload.webrtc_offer && { webrtc_offer: payload.webrtc_offer }),
        ...(payload.initial_question && {
          initial_question: payload.initial_question,
        }),
        ...(replacing && { visible_messages: payload.visible_messages }),
        operation: target.operation ?? 'create',
        request_bid: requestBid,
      };
      const result = await (
        payload.webrtc_offer
          ? this.postGptOffer(request, body, deadline)
          : createLiveFollowUpSession(shifuBid, outlineBid, body)
      ).catch(async (error: unknown) => {
        if (serial === this.serial && isLegacyCapacityRejection(error)) {
          // Legacy capacity rejection is known to happen before token minting.
          // Keep the previous owner; an unknown transport failure is different.
          this.lastRequest = previous;
        } else if (
          !payload.webrtc_offer &&
          owner.rotation_enabled &&
          serial === this.serial &&
          isCurrent() &&
          performance.now() < deadline
        ) {
          // A lost response may already have disclosed a credential. Inspect
          // metadata only; never repeat minting or cache/recover bearer tokens.
          await getLiveFollowUpOperationStatus(
            shifuBid,
            outlineBid,
            requestBid,
            target,
          ).catch(() => undefined);
        }
        throw error;
      });
      if (
        result &&
        ('ephemeral_token' in result || 'webrtc_answer' in result)
      ) {
        if (Boolean(payload.webrtc_offer) !== 'webrtc_answer' in result)
          throw new LiveFollowUpControlError('operation_conflict');
        // Return even a stale success so the controller can retire exactly its
        // own session. It must not overwrite a later request's recovery identity.
        if (serial === this.serial && result.request_bid === undefined) {
          this.lastRequest = null;
        }
        if (
          'webrtc_answer' in result &&
          typeof result.expires_in_ms === 'number'
        ) {
          // The server sampled the remaining lifetime during this request.
          // Bound playback conservatively, even on a delayed HTTP response.
          result.expires_in_ms -= performance.now() - issuedAfter;
        }
        return owner.rotation_enabled
          ? {
              ...result,
              previous_admission_revision: target.expected_admission_revision,
            }
          : result;
      }
      assertCurrent();
      if (!result || result.request_bid !== requestBid)
        throw new LiveFollowUpControlError('response_lost');
      if (result.operation_status === 'rejected') {
        this.lastRequest = previous;
        const serverTime = Date.parse(result.server_time ?? '');
        if (
          correction === 0 &&
          result.error_code === 'stale_request' &&
          Number.isFinite(serverTime)
        ) {
          this.clockOffsetMs = serverTime - Date.now();
          // GPT applies the offset on the next manual Start with a new offer.
          if (!payload.webrtc_offer) continue;
        }
        throw controlFailure(result);
      }
      throw new LiveFollowUpControlError(
        result.operation_status === 'pending' ? 'pending' : 'response_lost',
        result.retry_after_ms,
      );
    }
    throw new LiveFollowUpControlError('stale_request');
  }
}
