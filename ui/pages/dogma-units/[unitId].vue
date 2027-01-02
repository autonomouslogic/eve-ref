<script setup lang="ts">
import refdataApi from "~/refdata";
import CardWrapper from "~/components/cards/CardWrapper.vue";
import CardsContainer from "~/components/cards/CardsContainer.vue";
import {getIntRouteParam} from "~/lib/routeUtils";
import {tr} from "~/lib/translate";
import {displayFormulaFor} from "~/lib/dogmaUnits";

const route = useRoute();
const {locale} = useI18n();

const unitId = getIntRouteParam(route, "unitId");
const unit = await refdataApi.getUnit({unitId});
const displayFormula = displayFormulaFor(unitId);

useHead({
	title: unit.displayName || tr(unit.name, locale.value) || `Unit ${unitId}`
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
	</div>
</template>
