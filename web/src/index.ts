import { defineExtension, type Disposable } from "@hanafubuki/extension-sdk";
import { defineComponent, h } from "vue";
import HanakuraEmbed from "./HanakuraEmbed.vue";
import HanakuraSettings from "./HanakuraSettings.vue";
import { hostComponent, locale, strings } from "./locale";

export const TYPES = ["builtin:comfyui", "builtin:sd-webui"];
export default defineExtension({
  activate(api) {
    const Home = defineComponent({ inheritAttrs: false, setup: () => () => h(HanakuraEmbed, { api, scoped: false }) });
    const Instance = defineComponent({
      inheritAttrs: false, props: { instanceId: String },
      setup: props => () => h(HanakuraEmbed, { api, scoped: true, instanceId: props.instanceId }),
    });
    const Settings = defineComponent({ inheritAttrs: false, setup: () => () => h(HanakuraSettings, { api }) });
    const icon = hostComponent("lucide", "Boxes");
    let contributions: Disposable[] = [];
    let last = "";
    function register() {
      const lang = locale();
      if (lang === last) return;
      last = lang;
      const t = strings[lang];
      contributions.forEach(item => item.dispose());
      contributions = [
        api.contribute.page({ id: "hanakura", title: t.pageTitle, description: t.description, home: true, webuiTab: true, titleBar: true, icon, component: Home }),
        api.contribute.slot({ id: "models", slot: "management:sections", title: t.models, order: 30, group: "resources", types: TYPES, icon, component: Instance }),
        api.contribute.slot({ id: "settings", slot: "settings:sections", title: t.title, order: 10, icon, component: Settings }),
      ];
    }
    register();
    const observer = new MutationObserver(register);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
    api.onDispose(() => { observer.disconnect(); contributions.forEach(item => item.dispose()); });
  },
});
