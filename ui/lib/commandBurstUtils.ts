import type {Dbuff, DogmaTypeAttribute} from "~/refdata-openapi";
import {tr} from "./translate";

export const BURST_MODULE_VALUE_ATTRIBUTE_ID = 2469;

interface BuffSlotAttributes {
	idAttributeId: number;
	multiplierAttributeId: number;
	valueAttributeId: number;
}

const BUFF_SLOT_ATTRIBUTES: BuffSlotAttributes[] = [
	{idAttributeId: 2468, multiplierAttributeId: 2596, valueAttributeId: 2469},
	{idAttributeId: 2470, multiplierAttributeId: 2597, valueAttributeId: 2471},
	{idAttributeId: 2472, multiplierAttributeId: 2598, valueAttributeId: 2473},
	{idAttributeId: 2536, multiplierAttributeId: 2599, valueAttributeId: 2537},
];

export interface BuffSlot {
	dbuffId: number;
	strength: number;
	attributeIds: number[];
}

export type BuffFormat = "percent" | "signed" | "plain" | "multiplier" | "none";

export interface BuffDisplay {
	label: string;
	format: BuffFormat;
	value: number;
}

type DogmaTypeAttributes = { [key: string]: DogmaTypeAttribute };

export function buffSlots(dogmaAttributes: DogmaTypeAttributes): BuffSlot[] {
	const slots: BuffSlot[] = [];
	for (const slot of BUFF_SLOT_ATTRIBUTES) {
		const dbuffId = dogmaAttributes[slot.idAttributeId]?.value;
		if (!dbuffId) {
			continue;
		}
		const strength = dogmaAttributes[slot.multiplierAttributeId]?.value ?? dogmaAttributes[slot.valueAttributeId]?.value;
		if (strength === undefined) {
			continue;
		}
		slots.push({
			dbuffId,
			strength,
			attributeIds: [slot.idAttributeId, slot.multiplierAttributeId, slot.valueAttributeId],
		});
	}
	return slots;
}

export function burstModuleStrength(dogmaAttributes: DogmaTypeAttributes): number | undefined {
	return dogmaAttributes[BURST_MODULE_VALUE_ATTRIBUTE_ID]?.value;
}

export function burstModuleDisplay(strength: number): BuffDisplay {
	return {label: "Strength", format: "multiplier", value: strength};
}

export function buffDisplay(dbuff: Dbuff, strength: number, locale = "en"): BuffDisplay {
	const label = tr(dbuff.displayName, locale) || dbuff.developerDescription || "";
	if (dbuff.showOutputValueInUi === "Hide") {
		return {label, format: "none", value: strength};
	}
	const value = dbuff.showOutputValueInUi === "ShowInverted" ? -strength : strength;
	switch (dbuff.operationName) {
	case "PostPercent":
		return {label, format: "percent", value};
	case "ModAdd":
		return {label, format: "signed", value};
	default:
		return {label, format: "plain", value};
	}
}
