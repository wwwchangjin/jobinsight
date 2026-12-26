<script setup lang="ts">
import { computed } from 'vue'
import type { Resource } from '../insight'
import Glyph from './Glyph.vue'
const props = defineProps<{ items?: Resource[] }>()
const safeLinks = computed(() =>
  (props.items ?? []).filter((item) => {
    try {
      const u = new URL(item.url)
      return u.protocol === 'https:' && !u.username && !u.password
    } catch {
      return false
    }
  }),
)
</script>
<template>
  <div v-if="safeLinks.length" class="resource-list">
    <a
      v-for="item in safeLinks"
      :key="item.url"
      :href="item.url"
      target="_blank"
      rel="noopener noreferrer"
      referrerpolicy="no-referrer"
      :title="item.publisher + ' · 在新标签页打开'"
    >
      <span :class="{ search: item.kind === '搜索' }">{{ item.kind }}</span>
      <b>{{ item.title }}</b
      ><small>{{ item.publisher }}</small
      ><Glyph name="external" :size="14" />
    </a>
  </div>
</template>
<style scoped>
.resource-list {
  display: grid;
  gap: 7px;
  margin-top: 12px;
}
.resource-list a {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 12px;
  border: 1px solid #d8e9e6;
  border-radius: 9px;
  background: #f7fbfb;
  font-size: 13px;
  line-height: 1.5;
  color: #116d66;
  overflow-wrap: anywhere;
}
.resource-list a:hover {
  border-color: #4aaca1;
  background: #edf8f6;
}
.resource-list a b {
  font-weight: 600;
  flex: 1;
  min-width: 0;
}
.resource-list span {
  color: #116d66;
  font-weight: 600;
  background: #ddf1ed;
  border-radius: 5px;
  font-size: 11px;
  padding: 3px 6px;
}
.resource-list .search {
  background: #eceef4;
  color: #57647d;
}
.resource-list a small {
  color: var(--muted);
  font-size: 11px;
  max-width: 30%;
}
@media (max-width: 500px) {
  .resource-list a {
    gap: 7px;
    padding: 8px;
  }
  .resource-list a small {
    display: none;
  }
}
</style>
