<script setup lang="ts">
import {type Unit} from "~/refdata-openapi";
import FormattedNumber from "~/components/helpers/FormattedNumber.vue";
import {HARDPOINTS, LEVEL} from "~/lib/unitConstants";
import {decimalsFor} from "~/lib/dogmaUnits";

const props = defineProps<{
	value: number,
	unit: Unit
}>();

const noFormatUnitIds: number[] = [];
const ignoreSuffixUnitIds = [
	LEVEL,
	HARDPOINTS,
];

const displayName = computed(() => props.unit.displayName);
const unitId = computed(() => props.unit.unitId);

const spacer = computed(() => {
	if (displayName.value) {
		return displayName.value.length > 0 ? " " : "";
	}
	return "";
});

const displayUnit = computed(() => {
	if (unitId.value === undefined) {
		return false;
	}
	return props.unit?.displayName && !ignoreSuffixUnitIds.includes(unitId.value);
});

const decimals = computed(() => decimalsFor(unitId.value));
const formatNumber = computed(() => {
	if (unitId.value === undefined) {
		return true;
	}
	// return noDecimalUnitIds.includes(unitId.value) || twoDecimalUnitIds.includes(unitId.value);
	return !noFormatUnitIds.includes(unitId.value);
});
</script>

<template>
	<template v-if="formatNumber">
		<FormattedNumber :number="value" :min-decimals="decimals" :max-decimals="decimals" />
	</template>
	<template v-else>{{ value }}</template>
	<template v-if="displayUnit">
		{{spacer}}
		<template v-if="unit.displayName == 'm2'">m<sup>2</sup></template>
		<template v-else-if="unit.displayName == 'm3'">m<sup>3</sup></template>
		<template v-else>{{unit.displayName}}</template>
	</template>
</template>
