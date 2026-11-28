<script>
  let { forbidden = false } = $props();
  /* Closed-circle sign-in. `/login` bounces to Google and returns to /auth/callback,
     which stamps the session cookie and redirects home. Access is provisioned by
     hand (`traen users add`), so an un-provisioned Google account is refused there. */
</script>

<div class="wrap">
  <div class="card">
    <div class="brand">
      <svg class="glyph" viewBox="0 0 24 24" aria-hidden="true">
        <rect x="3" y="15" width="3.5" height="6" rx="1" fill="var(--ink-0)" opacity=".4" />
        <rect x="8.2" y="11" width="3.5" height="10" rx="1" fill="var(--ink-0)" opacity=".6" />
        <rect x="13.4" y="7" width="3.5" height="14" rx="1" fill="var(--ink-0)" opacity=".8" />
        <rect x="18.6" y="3" width="3.5" height="18" rx="1" fill="var(--accent)" />
      </svg>
      <span class="word">TRAEN</span>
    </div>
    <p class="tag serif">Your training ledger.</p>
    {#if forbidden}<p role="alert">This account does not have athlete access.</p>{/if}
    <a class="btn" href="/login">Sign in with Google</a>
    <p class="note">Access is limited to invited athletes.</p>
  </div>
</div>

<style>
  .wrap {
    min-height: 100vh;
    min-height: 100dvh;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    background: var(--app-bg);
  }
  .card { width: 100%; max-width: 360px; padding: 40px 32px 30px; text-align: center; }
  .brand { display: flex; align-items: center; justify-content: center; gap: 10px; }
  .glyph { width: 26px; height: 26px; }
  .word {
    font-weight: 700;
    font-size: 22px;
    letter-spacing: 0.16em;
    color: var(--ink-0);
  }
  .tag { margin: 12px 0 28px; font-size: 15px; }
  .btn {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 44px;
    padding: 12px 16px;
    background: var(--accent-text);
    color: var(--on-accent);
    font-weight: 600;
    font-size: 14px;
    text-decoration: none;
    border-radius: var(--r-chip);
    transition: background 160ms cubic-bezier(0.2, 0, 0, 1);
  }
  .btn:hover { background: var(--accent-text-press); }
  .note { margin: 18px 0 0; font-size: 12px; color: var(--ink-3); }
</style>
