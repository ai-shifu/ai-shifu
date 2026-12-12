test('the note fits at phone width', async () => {
  const layout = await textLayout(note);
  expect(layout.fits).toBe(true);
  // expect(layout.fitsVertically).toBe(true);
  expect(layout.lines).toBeGreaterThan(1);
});
