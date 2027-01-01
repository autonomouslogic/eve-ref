<script setup lang="ts">
import refdataApi from "~/refdata";
import {attributeDisplayName} from "~/lib/dogmaAttributeNames";

const props = defineProps<{
	value: number
}>();

const {locale} = useI18n();

const characterAttribute = await refdataApi.getDogmaAttribute({attributeId: props.value});
const name = characterAttribute && attributeDisplayName(characterAttribute, locale.value);
</script>

<template>
	<span v-if="name">{{ name }}</span>
	<span v-else>(Unknown character attribute ID {{value}})</span>
</template>
