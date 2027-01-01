<script setup lang="ts">
import SignedNumber from "~/components/dogma/units/SignedNumber.vue";

const props = defineProps<{
	value: number
}>();
</script>

<template>
	<SignedNumber :value="value" />%
</template>
