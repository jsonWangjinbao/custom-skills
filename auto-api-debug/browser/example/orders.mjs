// This fixture deliberately starts with the wrong mapping for the regression exercise.
export function orderQuery(storeId) {
  return new URLSearchParams({ shopId: storeId });
}
