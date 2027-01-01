import {INVERSE_ABSOLUTE_PERCENT, INVERSE_MODIFIER_PERCENT, MONEY} from "./unitConstants";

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
