import { expectBoxInsideParent, expectMarginWithin } from './layout-assertions';

describe('layout assertions', () => {
  test('rejects the overflowing login card from the one-sided margin check', () => {
    const card = { x: -20, y: 8, width: 430, height: 520 };
    const parent = { width: 390, height: 844 };

    expect(() => expectBoxInsideParent(card, parent, 0, 8)).toThrow(/overflow/);
    expect(() => expectMarginWithin(card.x, 0, 8)).toThrow(/overflow/);
    expect(() =>
      expectMarginWithin(parent.width - card.x - card.width, 0, 8),
    ).toThrow(/overflow/);
  });

  test('accepts a card whose margins sit inside the lower and upper bounds', () => {
    const card = { x: 4, y: 4, width: 382, height: 836 };
    const parent = { width: 390, height: 844 };

    expectBoxInsideParent(card, parent, 0, 8);
    expectMarginWithin(4, 0, 8);
  });

  test('rejects a lower bound that is above the upper bound', () => {
    expect(() => expectMarginWithin(4, 8, 0)).toThrow(/lower bound first/);
    expect(() =>
      expectBoxInsideParent(
        { x: 4, y: 4, width: 10, height: 10 },
        { width: 20, height: 20 },
        8,
        0,
      ),
    ).toThrow(/lower bound first/);
  });
});
