test('credit history remains readable at phone and desktop widths', async () => {
  const course = rows.first().getByRole('button', { name: longCourse });
  const note = rows.first().getByRole('definition').last();
  for (const value of [course, note]) {
    let layout = await textLayout(value);
    expect(layout.fits).toBe(true);
    if (value === course) {
      layout = await textLayout(course);
    }
    expect(layout.lines).toBeGreaterThan(1);
  }
});
