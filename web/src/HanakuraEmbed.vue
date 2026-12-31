<script setup lang="ts">
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { InfoBar } from "@hanafubuki/extension-sdk/ui";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { backendJson, entryPath, entryUrl } from "./client";
import { hostComponent, strings, useLocale } from "./locale";

const props = defineProps<{ api: ExtensionApi; scoped: boolean; instanceId?: string }>();
const current = useLocale();
const t = computed(() => strings[current.value]);
const LoadingState = hostComponent("ui", "LoadingState");
const url = ref<string | null>(null);
const failed = ref(false);
let controller: AbortController | null = null;

async function load() {
  controller?.abort();
  const request = new AbortController();
  controller = request;
  url.value = null;
  failed.value = false;
  const signal = request.signal;
  const timeout = setTimeout(() => request.abort(), 15000);
  try {
    const { scope, path } = entryPath(props.scoped, props.instanceId);
    for (;;) {
      const result = entryUrl(await backendJson(props.api, path, "GET", signal), scope);
      if (controller !== request || signal.aborted) return;
      if (result !== null) {
        url.value = result;
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 750));
      if (signal.aborted) throw Error("Startup timeout");
    }
  } catch {
    // Network/parser errors can contain the app URL (and its token). Do not
    // display or log them; give the user a retry in the current locale.
    if (controller === request) failed.value = true;
  } finally {
    clearTimeout(timeout);
  }
}

watch(() => [props.scoped, props.instanceId], load, { immediate: true });
onBeforeUnmount(() => { controller?.abort(); controller = null; });
</script>

<template>
  <section class="hf-hanakura-embed">
    <iframe v-if="url" :src="url" :title="t.title" referrerpolicy="no-referrer"
      sandbox="allow-scripts allow-same-origin allow-forms allow-downloads allow-popups"
      allow="clipboard-read; clipboard-write"
    />
    <InfoBar v-else-if="failed" severity="error" :message="t.unavailable">
      <template #action><button type="button" class="btn" @click="load">{{ t.retry }}</button></template>
    </InfoBar>
    <component v-else-if="LoadingState" :is="LoadingState" :text="t.loading" />
    <p v-else role="status">{{ t.loading }}</p>
  </section>
</template>

<style scoped>
.hf-hanakura-embed {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  min-height: 24rem;
  min-width: 0;
  overflow: hidden;
}
.hf-hanakura-embed iframe { display: block; flex: 1 1 0; width: 100%; min-height: 0; border: 0; }
</style>
