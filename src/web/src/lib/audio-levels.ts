export const AUDIO_LEVEL_COUNT = 64;

// Keep the raw RMS for activity detection. Display gain belongs to the waveform.
export function appendPcm16Level(levels: number[], frame: ArrayBuffer) {
  if (!frame.byteLength || frame.byteLength % 2) return 0;
  const samples = new Int16Array(frame);
  let energy = 0;
  for (const sample of samples) energy += sample * sample;
  const rms = Math.sqrt(energy / samples.length) / 32768;
  levels.push(rms);
  if (levels.length > AUDIO_LEVEL_COUNT) levels.shift();
  return rms;
}
