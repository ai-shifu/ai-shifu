// A one-sided margin can pass when the box overflows.
export type Box = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export type ParentSize = {
  width: number;
  height: number;
};

const overflowMessage = (
  side: string,
  margin: number,
  min: number,
  max: number,
) =>
  `${side} margin ${margin} is outside ${min}..${max}. A margin below ${min} means the box overflows its parent. Call expectMarginWithin(margin, min, max) or expectBoxInsideParent so both bounds are required.`;

export const expectMarginWithin = (
  margin: number,
  min: number,
  max: number,
): void => {
  if (min > max) {
    throw new Error(
      `expectMarginWithin needs the lower bound first (received ${min}..${max}).`,
    );
  }
  if (margin < min || margin > max) {
    throw new Error(overflowMessage('Box', margin, min, max));
  }
};

export const expectBoxInsideParent = (
  box: Box,
  parent: ParentSize,
  min: number,
  max: number,
): void => {
  if (min > max) {
    throw new Error(
      `expectBoxInsideParent needs the lower bound first (received ${min}..${max}).`,
    );
  }
  const margins: Array<[string, number]> = [
    ['left', box.x],
    ['right', parent.width - box.x - box.width],
    ['top', box.y],
    ['bottom', parent.height - box.y - box.height],
  ];
  for (const [side, margin] of margins) {
    if (margin < min || margin > max) {
      throw new Error(overflowMessage(side, margin, min, max));
    }
  }
};
