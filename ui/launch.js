/** A mount auto-opens at most once; a failure is retried only by the user's click. */
export function createLauncher(request, open, onState) {
  let active = false;
  let attempted = false;
  let epoch = 0;
  let pending = null;

  function launch() {
    if (!active) return Promise.resolve();
    if (pending) return pending;
    const generation = epoch;
    const valid = () => active && epoch === generation;
    onState("opening");
    const attempt = Promise.resolve().then(async () => {
      try {
        if (!valid()) return;
        const { serviceId, relativePath } = await request();
        if (!valid()) return;
        await open(serviceId, relativePath);
        if (valid()) onState("opened");
      } catch {
        // The returned path may contain a token. Never print it or include it in errors.
        if (valid()) onState("failed");
      } finally {
        if (pending === attempt) pending = null;
      }
    });
    pending = attempt;
    return attempt;
  }

  function setActive(value) {
    if (value !== active) {
      active = value;
      ++epoch;
      pending = null;
    }
    if (active && !attempted) {
      attempted = true;
      return launch();
    }
  }
  return { launch, setActive };
}
