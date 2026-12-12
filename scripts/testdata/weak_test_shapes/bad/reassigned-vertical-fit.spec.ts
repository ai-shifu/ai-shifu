function textLayout(value: Locator) {
  return value.evaluate(element => {
    const range = document.createRange();
    range.selectNodeContents(element);
    const rects = Array.from(range.getClientRects());
    const bounds = element.getBoundingClientRect();
    return {
      fits: rects.every(
        rect => rect.left >= bounds.left - 1 && rect.right <= bounds.right + 1,
      ),
      // Against the element's own box, not the page viewport, so a note that
      // sits below the fold can still be fully readable inside its scroller.
      fitsVertically: rects.every(
        rect => rect.top >= bounds.top - 1 && rect.bottom <= bounds.bottom + 1,
      ),
      lines: new Set(rects.map(rect => rect.top)).size,
    };
  });
}

test('credit history remains readable at phone and desktop widths', async () => {
  const course = rows.first().getByRole('button', { name: longCourse });
  const note = rows.first().getByRole('definition').last();
  for (const value of [course, note]) {
    let layout = await textLayout(value);
    const sample = (await value.innerText()).slice(0, 24);
    expect(layout.fits, `${sample} horizontal`).toBe(true);
    expect(layout.lines).toBeGreaterThan(1);
    layout = await textLayout(course);
    expect(layout.fitsVertically, `${sample} vertical`).toBe(true);
  }
});
