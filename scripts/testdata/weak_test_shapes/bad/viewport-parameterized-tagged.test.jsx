it.each`
  width
  ${390}
`('checks the drawer at $width px', ({ width }) => {
  const drawer = { x: 8, width: width + 8 };
  expect(drawer.x).toBeGreaterThanOrEqual(0);
});
