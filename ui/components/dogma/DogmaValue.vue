<script setup lang="ts">
import UnitValue from "~/components/dogma/UnitValue.vue";
import TypeLink from "~/components/helpers/TypeLink.vue";
import GroupLink from "~/components/helpers/GroupLink.vue";
import MetaGroupLink from "~/components/helpers/MetaGroupLink.vue";
import FormattedNumber from "~/components/helpers/FormattedNumber.vue";
import {dogmaLinkKind} from "~/lib/dogmaLinks";
import {dogmaDisplayOverride} from "~/lib/dogmaDisplayOverrides";
import {type DogmaAttribute} from "~/refdata-openapi";

const props = defineProps<{
	value: number,
	attribute: DogmaAttribute
}>();

const linkKind = computed(() => dogmaLinkKind(props.attribute?.attributeId));
const displayOverride = computed(() => dogmaDisplayOverride(props.attribute?.attributeId, props.value));
const unitId = computed(() => displayOverride.value?.unitId ?? props.attribute?.unitId);
const displayValue = computed(() => parseFloat(`${props.value}`) * (displayOverride.value?.scale ?? 1));
</script>

<template>
	<template v-if="attribute">
		<TypeLink v-if="linkKind === 'type' && value" :type-id="value" />
		<GroupLink v-else-if="linkKind === 'group' && value" :group-id="value" />
		<MetaGroupLink v-else-if="linkKind === 'metaGroup' && value" :meta-group-id="value" />
		<FormattedNumber v-else-if="displayOverride?.plainNumber" :number="value" />
		<UnitValue v-else-if="unitId" :value="displayValue" :unit-id="unitId" />
		<span v-else>{{ props.value }}</span>
	</template>
</template>
