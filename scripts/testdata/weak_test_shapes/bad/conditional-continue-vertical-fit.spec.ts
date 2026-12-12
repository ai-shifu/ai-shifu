test('credit history remains readable at phone and desktop widths', async () => {
  const course = rows.first().getByRole('button', { name: longCourse });
  const note = rows.first().getByRole('definition').last();
  for (const value of [course, note]) {
    const layout = await textLayout(value);
    const sample = (await value.innerText()).slice(0, 24);
    expect(layout.fits, `${sample} horizontal`).toBe(true);
    expect(layout.lines).toBeGreaterThan(1);
    if (value === note) continue;
    expect(layout.fitsVertically, `${sample} vertical`).toBe(true);
  }
});
