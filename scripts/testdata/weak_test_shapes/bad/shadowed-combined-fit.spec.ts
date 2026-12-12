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

function horizontalLayout(value: Locator) {
  return value.evaluate(element => {
    const range = document.createRange();
    range.selectNodeContents(element);
    const rects = Array.from(range.getClientRects());
    const bounds = element.getBoundingClientRect();
    return {
      fits: rects.every(
        rect => rect.left >= bounds.left - 1 && rect.right <= bounds.right + 1,
      ),
      lines: new Set(rects.map(rect => rect.top)).size,
    };
  });
}

test('credit history remains readable at phone and desktop widths', async () => {
  const course = rows.first().getByRole('button', { name: longCourse });
  const note = rows.first().getByRole('definition').last();
  const textLayout = horizontalLayout;
  for (const value of [course, note]) {
    const layout = await textLayout(value);
    const sample = (await value.innerText()).slice(0, 24);
    expect(layout.fits, `${sample} horizontal`).toBe(true);
    expect(layout.lines).toBeGreaterThan(1);
  }
});
