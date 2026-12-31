<script setup lang="ts">
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { InfoBar, PanelHeader, SettingsGroup, SettingsRow, SettingsSwitch } from "@hanafubuki/extension-sdk/ui";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { backendJson } from "./client";
import { strings, useLocale } from "./locale";
import preferences from "./preferences.json";

const props = defineProps<{ api: ExtensionApi }>();
const lang = useLocale();
const t = computed(() => strings[lang.value]);
const values = ref<Record<string, unknown>>({});
const loading = ref(true);
const saving = ref(false);
const failed = ref(false);
let alive = true;
let controller: AbortController | null = null;
const tracking = preferences.filter(item => item.key !== "openLibraryFirst");
const library = preferences.filter(item => item.key === "openLibraryFirst");

function value(item: typeof preferences[number]): boolean {
  const data = values.value[item.key];
  return typeof data === "boolean" ? data : item.default;
}
async function load() {
  loading.value = true;
  failed.value = false;
  try {
    const result = await props.api.settings.get();
    if (alive) values.value = result;
  } catch { if (alive) failed.value = true; }
  finally { if (alive) loading.value = false; }
}
async function save(key: string, next: unknown) {
  if (!preferences.some(item => item.key === key) || saving.value || loading.value || typeof next !== "boolean") return;
  saving.value = true;
  failed.value = false;
  const request = new AbortController(); controller = request;
  const timeout = setTimeout(() => request.abort(), 5000);
  try {
    const result = await props.api.settings.patch({ [key]: next });
    if (alive) values.value = result;
    await backendJson(props.api, "/reconcile", "POST", request.signal);
  } catch { if (alive) failed.value = true; }
  finally { clearTimeout(timeout); if (alive) saving.value = false; }
}
onMounted(load);
onBeforeUnmount(() => { alive = false; controller?.abort(); });
</script>

<template>
  <section class="hf-hanakura-settings">
    <PanelHeader :title="t.settings" :description="t.help" description-as-help />
    <InfoBar v-if="failed" severity="error" :message="t.failed">
      <template #action><button class="btn" type="button" :disabled="loading || saving" @click="load">{{ t.retry }}</button></template>
    </InfoBar>
    <SettingsGroup v-for="group in [{ title: t.tracking, items: tracking }, { title: t.library, items: library }]" :key="group.title" :title="group.title">
      <SettingsRow v-for="item in group.items" :key="item.key" :title="item.label[lang]" :description="item.help[lang]" :control-id="'hanakura-' + item.key">
        <SettingsSwitch :id="'hanakura-' + item.key" :model-value="value(item)" :aria-label="item.label[lang]" :disabled="loading || saving" @update:model-value="(next: boolean) => save(item.key, next)" />
      </SettingsRow>
    </SettingsGroup>
  </section>
</template>

<style scoped>
.hf-hanakura-settings { display: grid; gap: var(--space-6, 24px); padding: var(--space-4, 16px); min-width: 0; }
</style>
