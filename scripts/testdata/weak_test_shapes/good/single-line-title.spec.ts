test('the header and note fit at phone width', async () => {
  const titleLayout = await textLayout(title);
  const noteLayout = await textLayout(note);
  expect(titleLayout.fits).toBe(true);
  expect(noteLayout.fits).toBe(true);
  expect(noteLayout.fitsVertically).toBe(true);
  expect(noteLayout.lines).toBeGreaterThanOrEqual(2);
});
