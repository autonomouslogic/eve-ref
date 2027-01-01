<script setup lang="ts">

const props = defineProps<{
	value: number
}>();
</script>

<template>
	<template v-if="value == 1">Male</template>
	<template v-else-if="value == 2">Unisex</template>
	<template v-else-if="value == 3">Female</template>
	<template v-else>{{ value }}</template>
</template>
