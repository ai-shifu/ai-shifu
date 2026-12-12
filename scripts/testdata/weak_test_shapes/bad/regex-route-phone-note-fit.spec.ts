test('credit history remains readable at phone and desktop widths', async () => {
  const course = rows.first().getByRole('button', { name: longCourse });
  const note = rows.first().getByRole('definition').last();
  await page.route(/\/api\//, route => {
    route.continue();
  });
  for (const value of [course, note]) {
    const layout = await textLayout(value);
    expect(layout.fits).toBe(true);
    expect(layout.lines).toBeGreaterThan(1);
  }
});
