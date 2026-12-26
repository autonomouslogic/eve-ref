<script setup lang="ts">
import {type DogmaAttribute} from "~/refdata-openapi";

const iconServer = "https://icons.jita.space";

const props = defineProps<{
	dogmaAttribute: DogmaAttribute,
	size?: number
}>();

const realSize = props.size || 25;
const iconId = props.dogmaAttribute.iconId || 0;
const iconUrl = `${iconServer}/icons/${iconId}`;
</script>

<template>
	<img :src="iconUrl" :width="realSize" :height="realSize" :style="`width:${realSize}px;height:${realSize}px;`" />
</template>

<style scoped>
img {
  display: inline-block;
}
</style>
