test('the tile fits the board', () => {
  const tile = placeTile(board);
  expect(tile.fits).toBe(true);
});
