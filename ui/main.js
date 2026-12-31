import { ready, call, openServiceWebview, onLocale, locale } from "../__hanafubuki/frame.js";

const status = document.getElementById("status");
const button = document.getElementById("open");
let busy = false;
let state = "ready";
const words = {
  en: { open: "Open Hanakura", loading: "Starting Hanakura…", ready: "Open your model library.", failed: "Unable to open Hanakura. Check the instance and retry." },
  zh: { open: "打开 Hanakura", loading: "正在启动 Hanakura…", ready: "打开模型库。", failed: "无法打开 Hanakura。请检查实例或重试。" }
};
function render() {
  const language = locale()?.startsWith("zh") ? "zh" : "en";
  button.textContent = words[language].open;
  status.textContent = words[language][state];
  button.disabled = busy;
}
async function open() {
  if (busy) return;
  busy = true;
  state = "loading";
  render();
  try {
    const { serviceId, relativePath } = await call("open");
    await openServiceWebview(serviceId, relativePath);
    state = "ready";
  } catch {
    // The returned path may contain an access token; do not print it or include it in errors.
    state = "failed";
  } finally {
    busy = false;
    render();
  }
}
button.addEventListener("click", open);
onLocale(render);
ready();
render();
void open();
