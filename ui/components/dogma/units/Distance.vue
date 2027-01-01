<script setup lang="ts">
import FormattedNumber from "~/components/helpers/FormattedNumber.vue";
import {scaleDistance} from "~/lib/distanceUtils";

const props = defineProps<{
	value: number
}>();

const scaled = computed(() => scaleDistance(props.value));
const maxDecimals = computed(() => scaled.value.unit === "m" ? undefined : 1);
</script>

<template>
	<FormattedNumber :number="scaled.value" :max-decimals="maxDecimals" /> {{ scaled.unit }}
</template>
