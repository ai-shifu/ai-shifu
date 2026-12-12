test('the note fits at phone width', async () => {
  const layout = await textLayout(note);
  expect(layout.fits).toBe(true);
  const vertical = layout.fitsVertically;
  expect(layout.lines).toBeGreaterThan(1);
});
