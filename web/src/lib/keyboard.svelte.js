// The phone's on-screen keyboard, as the Coach screen lays itself out around it (AppShell reads this).
// While the composer has focus on a touch screen the keyboard is up: the tab bar steps aside, since the
// keyboard covers it, and the composer sits on the keyboard. Android Chrome shrinks the page for the
// keyboard by itself (the viewport's `interactive-widget=resizes-content`); iOS Safari keeps the page's
// height and pans the visible part over it, so there the screen takes the visible part's height and
// place (`height`, `top`, from `visualViewport`) and its top bar stays in view.
export const keyboard = $state({ open: false, height: null, top: 0 });

/** Follow the keyboard while `field` has focus; answers the cleanup. */
export function watchKeyboard(field) {
  const viewport = window.visualViewport ?? null;
  let focused = document.activeElement === field;
  function update() {
    keyboard.open = focused;
    // The visible part is shorter than the page: the keyboard covers the rest (iOS).
    const covered = focused && viewport && viewport.height < window.innerHeight - 1;
    keyboard.height = covered ? Math.round(viewport.height) : null;
    keyboard.top = covered ? Math.max(0, Math.round(viewport.offsetTop)) : 0;
  }
  const onFocus = () => { focused = true; update(); };
  const onBlur = () => { focused = false; update(); };
  field.addEventListener("focus", onFocus);
  field.addEventListener("blur", onBlur);
  viewport?.addEventListener("resize", update);
  viewport?.addEventListener("scroll", update);
  update();
  return () => {
    field.removeEventListener("focus", onFocus);
    field.removeEventListener("blur", onBlur);
    viewport?.removeEventListener("resize", update);
    viewport?.removeEventListener("scroll", update);
    Object.assign(keyboard, { open: false, height: null, top: 0 });
  };
}
