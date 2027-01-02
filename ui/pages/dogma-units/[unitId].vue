<script setup lang="ts">
import {onMounted, ref} from "vue";
import refdataApi from "~/refdata";
import {type DogmaAttribute} from "~/refdata-openapi";
import CardWrapper from "~/components/cards/CardWrapper.vue";
import CardsContainer from "~/components/cards/CardsContainer.vue";
import DogmaAttributeLink from "~/components/helpers/DogmaAttributeLink.vue";
import {getIntRouteParam} from "~/lib/routeUtils";
import {tr} from "~/lib/translate";
import {attributesUsingUnit, displayFormulaFor} from "~/lib/dogmaUnits";

const route = useRoute();
const {locale} = useI18n();

const unitId = getIntRouteParam(route, "unitId");
const unit = await refdataApi.getUnit({unitId});
const usingAttributes = ref<DogmaAttribute[]>();
const displayFormula = displayFormulaFor(unitId);

useHead({
	title: unit.displayName || tr(unit.name, locale.value) || `Unit ${unitId}`
});

onMounted(async () => {
	const attributeIds = await refdataApi.getAllDogmaAttributes();
	const attributes = await Promise.all(attributeIds.map((attributeId) => refdataApi.getDogmaAttribute({attributeId})));
	usingAttributes.value = attributesUsingUnit(attributes, unitId);
});
</script>

<template>
	<div>
		<h1 v-if="unit.displayName || unit.name" class="mb-3">
			{{ tr(unit.name, locale) || unit.displayName }}
		</h1>
		<p v-if="unit.description">{{ tr(unit.description, locale) }}</p>
		<CardsContainer>
			<CardWrapper title="Dogma unit">
				<ul>
					<li>Unit ID: {{ unit.unitId }}</li>
					<li v-if="unit.name">Name: {{ tr(unit.name, locale) }}</li>
					<li>Display name: {{ unit.displayName }}</li>
					<li v-if="unit.description">Description: {{ tr(unit.description, locale) }}</li>
					<li v-if="displayFormula">Formatting: {{ displayFormula }}</li>
				</ul>
			</CardWrapper>
		</CardsContainer>

		<h2 class="mt-6 mb-3">Attributes using this unit</h2>
		<p v-if="usingAttributes === undefined">Loading attributes...</p>
		<p v-else-if="usingAttributes.length === 0">No dogma attributes use this unit.</p>
		<table v-else class="standard-table">
			<thead>
				<tr>
					<th>ID</th>
					<th>Attribute</th>
				</tr>
			</thead>
			<tbody>
				<tr v-for="attribute in usingAttributes" :key="attribute.attributeId">
					<td>{{ attribute.attributeId }}</td>
					<td>
						<DogmaAttributeLink :attribute="attribute" />
					</td>
				</tr>
			</tbody>
		</table>
	</div>
</template>
