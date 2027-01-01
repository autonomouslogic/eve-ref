import {MODIFIER_REAL_PERCENT, SECOND} from "./unitConstants";

export interface DogmaDisplayOverride {
	unitId?: number;
	scale?: number;
	plainNumber?: boolean;
	appliesTo?: (value: number) => boolean;
}

const displayOverrideByAttributeId = new Map<number, DogmaDisplayOverride>([
	[1382, {unitId: SECOND, scale: 60}], // wormholeMaxStableTime, stored in minutes
	[1640, {plainNumber: true}], // importTaxMultiplier
	[1641, {plainNumber: true}], // exportTaxMultiplier
	[306, {unitId: MODIFIER_REAL_PERCENT, appliesTo: (value) => value < 0}], // maxVelocityModifier
]);

export function dogmaDisplayOverride(attributeId: number | undefined, value: number): DogmaDisplayOverride | undefined {
	if (attributeId === undefined) {
		return undefined;
	}
	const override = displayOverrideByAttributeId.get(attributeId);
	if (override?.appliesTo && !override.appliesTo(value)) {
		return undefined;
	}
	return override;
}
