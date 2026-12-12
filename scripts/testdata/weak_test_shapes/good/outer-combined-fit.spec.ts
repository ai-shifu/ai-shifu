function textLayout(value: Locator) {
  return value.evaluate(element => {
    const range = document.createRange();
    range.selectNodeContents(element);
    const rects = Array.from(range.getClientRects());
    const bounds = element.getBoundingClientRect();
    return {
      fits: rects.every(
        rect =>
          rect.left >= bounds.left - 1 &&
          rect.right <= bounds.right + 1 &&
          rect.top >= bounds.top - 1 &&
          rect.bottom <= bounds.bottom + 1,
      ),
      lines: new Set(rects.map(rect => rect.top)).size,
    };
  });
}

test('credit history remains readable at phone and desktop widths', async () => {
  const note = rows.first().getByRole('definition').last();
  const layout = await textLayout(note);
  if (phoneWidth) {
    expect(layout.fits).toBe(true);
    expect(layout.lines).toBeGreaterThan(1);
  }
});
