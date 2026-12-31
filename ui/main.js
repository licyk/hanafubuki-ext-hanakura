import { ready, call, openServiceWebview, onBackend, onLocale } from "../__hanafubuki/frame.js";
import { createLauncher } from "./launch.js";

const status = document.getElementById("status");
const button = document.getElementById("open");
let phase = "idle";
let active = false;
let language = "en";
const words = {
  en: { open: "Open Hanakura", retry: "Retry", idle: "Preparing Hanakura…", opening: "Starting Hanakura…", opened: "The model library is open.", unavailable: "The extension backend is not ready.", failed: "Unable to open Hanakura. Check the instance and retry." },
  zh: { open: "打开 Hanakura", retry: "重试", idle: "正在准备 Hanakura…", opening: "正在启动 Hanakura…", opened: "模型库已打开。", unavailable: "扩展后端尚未就绪。", failed: "无法打开 Hanakura，请检查实例并重试。" }
};
function render() {
  button.textContent = phase === "failed" ? words[language].retry : words[language].open;
  status.textContent = words[language][phase];
  button.disabled = !active || phase === "opening";
}
const launcher = createLauncher(
  () => call("open"),
  (serviceId, relativePath) => openServiceWebview(serviceId, relativePath),
  (state) => { phase = state; render(); },
);
button.onclick = () => launcher.launch();
onLocale((value) => { language = value.startsWith("zh") ? "zh" : "en"; render(); });
onBackend(({ state }) => {
  active = state === "active";
  if (!active) phase = state === "failed" || state === "stopped" ? "unavailable" : "idle";
  else if (phase === "unavailable") phase = "idle";
  void launcher.setActive(active);
  render();
});
window.addEventListener("pagehide", () => { launcher.setActive(false); }, { once: true });
render();
ready();
