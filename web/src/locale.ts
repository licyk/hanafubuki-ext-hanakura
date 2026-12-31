import { onBeforeUnmount, onMounted, ref, type Component } from "vue";

export const strings = {
  en: {
    title: "Hanakura", models: "Model Management", pageTitle: "Hanakura models", description: "Browse local models or download new ones",
    loading: "Starting model library…", unavailable: "The model library is unavailable. Try again.",
    retry: "Retry", settings: "Hanakura settings", tracking: "Instance tracking", library: "Model library",
    failed: "Could not read or update preferences. Retry.",
    help: "Automatically track model folders of supported ComfyUI and Stable Diffusion WebUI instances. You can disable tracking for either type and choose whether the global entry opens the model library or browse page first. Instance entries always open that instance’s model library. Turning tracking off never deletes models.",
  },
  zh: {
    title: "Hanakura", models: "模型管理", pageTitle: "Hanakura 模型", description: "查看本地模型，或下载新模型",
    loading: "正在启动模型库…", unavailable: "模型库暂不可用，请重试。",
    retry: "重试", settings: "Hanakura 设置", tracking: "实例追踪", library: "模型库",
    failed: "无法读取或更新设置，请重试。",
    help: "自动追踪受支持的 ComfyUI 和 Stable Diffusion WebUI 模型目录。可以分别关闭两类实例的追踪，并选择全局入口优先打开模型库或浏览页。实例入口始终打开该实例的模型库。关闭追踪不会删除模型文件。",
  },
};
export type Locale = keyof typeof strings;
export function locale(): Locale {
  return (document.documentElement.lang || navigator.language).startsWith("zh") ? "zh" : "en";
}
export function useLocale() {
  const current = ref(locale());
  const observer = new MutationObserver(() => { current.value = locale(); });
  onMounted(() => observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] }));
  onBeforeUnmount(() => observer.disconnect());
  return current;
}
export function hostComponent(group: "ui" | "lucide", name: string): Component | undefined {
  const runtime = globalThis as { __hanafubukiRuntime?: Record<string, Record<string, Component>> };
  return runtime.__hanafubukiRuntime?.[group]?.[name];
}
