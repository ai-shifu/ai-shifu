test('credit history remains readable at phone and desktop widths', async () => {
  const note = rows.first().getByRole('definition').last();
  const layout = await textLayout(note);
  expect(layout.fitsVertically).toBe(true);
  if (phoneWidth) {
    expect(layout.fits).toBe(true);
    expect(layout.lines).toBeGreaterThan(1);
  }
});
