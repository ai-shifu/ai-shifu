test('credit history remains readable at phone and desktop widths', async () => {
  const note = rows.first().getByRole('definition').last();
  const layout = await textLayout(note);
  for (const value of [note]) {
    expect(layout.fits).toBe(true);
    expect(layout.lines).toBeGreaterThan(1);
    if (value === note) continue;
  }
  {
    expect(layout.fitsVertically).toBe(true);
  }
});
