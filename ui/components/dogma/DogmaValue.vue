<script setup lang="ts">
import UnitValue from "~/components/dogma/UnitValue.vue";
import TypeLink from "~/components/helpers/TypeLink.vue";
import GroupLink from "~/components/helpers/GroupLink.vue";
import MetaGroupLink from "~/components/helpers/MetaGroupLink.vue";
import {dogmaLinkKind} from "~/lib/dogmaLinks";
import {formatDogmaValue} from "~/lib/dogmaFormats";
import {type DogmaAttribute} from "~/refdata-openapi";

const props = defineProps<{
	value: number,
	attribute: DogmaAttribute
}>();

const linkKind = computed(() => dogmaLinkKind(props.attribute?.attributeId));
const formatted = computed(() => formatDogmaValue(props.attribute?.attributeId, props.value));
</script>

<template>
	<template v-if="attribute">
		<TypeLink v-if="linkKind === 'type' && value" :type-id="value" />
		<GroupLink v-else-if="linkKind === 'group' && value" :group-id="value" />
		<MetaGroupLink v-else-if="linkKind === 'metaGroup' && value" :meta-group-id="value" />
		<span v-else-if="formatted !== undefined">{{ formatted }}</span>
		<UnitValue v-else-if="attribute.unitId" :value="parseFloat(`${value}`)" :unit-id="attribute.unitId" />
		<span v-else>{{ props.value }}</span>
	</template>
</template>
