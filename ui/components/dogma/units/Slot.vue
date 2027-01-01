<script setup lang="ts">

const props = defineProps<{
	value: number
}>();
</script>

<template>
	Slot {{ value }}
</template>
