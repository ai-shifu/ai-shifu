test('credit history remains readable at phone and desktop widths', async () => {
  const course = rows.first().getByRole('button', { name: longCourse });
  const note = rows.first().getByRole('definition').last();
  for (const value of [course, note]) {
    const layout = await textLayout(value);
    if (value === note) {
      expect(layout.fits).toBe(true);
      expect(layout.fitsVertically).toBe(true);
      expect(layout.lines).toBeGreaterThan(1);
    } else {
      expect(layout.fits).toBe(true);
    }
  }
});
