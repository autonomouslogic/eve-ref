<script setup lang="ts">
import refdataApi from "~/refdata";
import InternalLink from "~/components/helpers/InternalLink.vue";
import {tr} from "~/lib/translate";

const {locale} = useI18n();

const props = defineProps<{
	unitId: number
}>();

const unit = await refdataApi.getUnit({unitId: props.unitId});
const label = computed(() => tr(unit.name, locale.value) || unit.displayName || `Unit ${props.unitId}`);
</script>

<template>
	<InternalLink :to="`/dogma-units/${props.unitId}`">{{ label }}</InternalLink>
</template>
