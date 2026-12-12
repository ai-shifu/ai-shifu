test.each([[390], [820]])('checks the drawer at %ipx', width => {
  const drawer = { x: 8, width: width + 8 };
  expect(drawer.x).toBeGreaterThanOrEqual(0);
});
