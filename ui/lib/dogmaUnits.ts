import type {DogmaAttribute} from "~/refdata-openapi";
import {INVERSE_ABSOLUTE_PERCENT, INVERSE_MODIFIER_PERCENT, MODIFIER_PERCENT, MONEY} from "./unitConstants";

const inverseUnitIds = [INVERSE_ABSOLUTE_PERCENT, INVERSE_MODIFIER_PERCENT];

export function isInverseUnit(unitId: number | undefined): boolean {
	return unitId !== undefined && inverseUnitIds.includes(unitId);
}

export function toDisplayValue(unitId: number | undefined, value: number): number {
	return isInverseUnit(unitId) ? 1 - value : value;
}

export function toModifierPercent(value: number): number {
	return (value - 1) * 100;
}

export function decimalsFor(unitId: number | undefined): number | undefined {
	return unitId === MONEY ? 2 : undefined;
}

export function displayFormulaFor(unitId: number | undefined): string | undefined {
	if (isInverseUnit(unitId)) {
		return "The site shows 1 - value.";
	}
	if (unitId === MODIFIER_PERCENT) {
		return "The site shows (value - 1) × 100 as a percentage.";
	}
	return undefined;
}

export function attributesUsingUnit(attributes: DogmaAttribute[], unitId: number): DogmaAttribute[] {
	return attributes.filter((attribute) => attribute.unitId === unitId);
}
