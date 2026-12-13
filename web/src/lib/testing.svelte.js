// What the dashboard's test files share that needs a rune. Only tests import this module; nothing ships it.

/** Props a test can change after `mount`, as a parent's state changes a child's. */
export function liveProps(initial) {
  const props = $state(initial);
  return props;
}
