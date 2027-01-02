<script setup lang="ts">
import refdataApi from "~/refdata";
import DogmaUnitLink from "~/components/helpers/DogmaUnitLink.vue";

const unitIds: number[] = await refdataApi.getAllUnits();
useHead({
	title: "Dogma Units"
});
</script>

<template>
	<div>
		<h1 class="mb-3">Dogma units</h1>

		<ClientOnly>
			<table class="standard-table">
				<thead>
					<tr>
						<th>ID</th>
						<th>Name</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="unitId in unitIds" :key="unitId">
						<td>{{ unitId }}</td>
						<td>
							<DogmaUnitLink :unit-id="unitId" />
						</td>
					</tr>
				</tbody>
			</table>
		</ClientOnly>
	</div>
</template>
