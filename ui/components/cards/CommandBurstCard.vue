<script setup lang="ts">
import type {Dbuff, DogmaAttribute, InventoryType} from "~/refdata-openapi";
import refdataApi from "~/refdata";
import CardWrapper from "~/components/cards/CardWrapper.vue";
import DogmaListItems from "~/components/cards/DogmaListItems.vue";
import AttributeList from "~/components/attr/AttributeList.vue";
import AttributeListItem from "~/components/attr/AttributeListItem.vue";
import FormattedNumber from "~/components/helpers/FormattedNumber.vue";
import SignedNumber from "~/components/dogma/units/SignedNumber.vue";
import SignedPercent from "~/components/dogma/units/SignedPercent.vue";
import {
	type BuffDisplay,
	buffDisplay,
	buffSlots,
	burstModuleDisplay,
	burstModuleStrength
} from "~/lib/commandBurstUtils";

const props = defineProps<{
	title: string,
	inventoryType: InventoryType,
	dogmaAttributes: DogmaAttribute[]
}>();

const {locale} = useI18n();
const dogmaValues = props.inventoryType.dogmaAttributes ?? {};
const slots = buffSlots(dogmaValues);

async function fetchDbuff(dbuffId: number): Promise<Dbuff | undefined> {
	try {
		return await refdataApi.getDbuff({dbuffId});
	} catch {
		return undefined;
	}
}

const dbuffs = await Promise.all(slots.map((slot) => fetchDbuff(slot.dbuffId)));

const rows: BuffDisplay[] = [];
const rawAttributeIds: number[] = [];
slots.forEach((slot, index) => {
	const dbuff = dbuffs[index];
	if (dbuff) {
		rows.push(buffDisplay(dbuff, slot.strength, locale.value));
	} else {
		rawAttributeIds.push(...slot.attributeIds);
	}
});

const moduleStrength = slots.length === 0 ? burstModuleStrength(dogmaValues) : undefined;
if (moduleStrength !== undefined) {
	rows.push(burstModuleDisplay(moduleStrength));
}

const rawAttributes = props.dogmaAttributes.filter((attribute) =>
	attribute.attributeId !== undefined && rawAttributeIds.includes(attribute.attributeId)
);

function keyLabel(row: BuffDisplay): string {
	return row.format === "none" ? row.label : `${row.label}:`;
}
</script>

<template>
	<CardWrapper v-if="rows.length > 0 || rawAttributes.length > 0" :title="title">
		<AttributeList :elements="rows.length + rawAttributes.length">
			<AttributeListItem v-for="(row, index) in rows" :key="index">
				<template v-slot:key>{{ keyLabel(row) }}</template>
				<SignedPercent v-if="row.format === 'percent'" :value="row.value" />
				<SignedNumber v-else-if="row.format === 'signed'" :value="row.value" />
				<FormattedNumber v-else-if="row.format === 'plain'" :number="row.value" />
				<template v-else-if="row.format === 'multiplier'">
					<FormattedNumber :number="row.value" /> x
				</template>
			</AttributeListItem>
			<DogmaListItems v-if="rawAttributes.length > 0" :inventory-type="inventoryType" :dogma-attributes="rawAttributes" />
		</AttributeList>
	</CardWrapper>
</template>
