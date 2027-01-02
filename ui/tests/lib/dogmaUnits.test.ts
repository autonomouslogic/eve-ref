import {describe, expect, it} from "vitest";
import {
	attributesUsingUnit,
	decimalsFor,
	displayFormulaFor,
	toDisplayValue,
	toModifierPercent
} from "../../lib/dogmaUnits";
import {type DogmaAttribute} from "../../refdata-openapi";
import {
	ABSOLUTE_PERCENT,
	HITPOINTS,
	INVERSE_ABSOLUTE_PERCENT,
	INVERSE_MODIFIER_PERCENT,
	KILOGRAM,
	MEGAWATTS,
	METER,
	MODIFIER_PERCENT,
	MONEY
} from "../../lib/unitConstants";

describe("toDisplayValue", () => {
	it.each([
		// From SDE dogma: Used for resistance. 0.0 = 100% 1.0 = 0%
		[INVERSE_ABSOLUTE_PERCENT, 0.0, 1.0],
		[INVERSE_ABSOLUTE_PERCENT, 1.0, 0.0],
		// From SDE dogma: Used to modify damage resistance. Damage resistance bonus. 0.1 = 90% 0.9 = 10%
		[INVERSE_MODIFIER_PERCENT, 0.1, 0.9],
		[INVERSE_MODIFIER_PERCENT, 0.9, 0.1],
		[INVERSE_MODIFIER_PERCENT, 1.1, -0.1], // from in-game Small Processor Overclocking Unit II
	])("inverts unit %i value %f to %f", (unitId: number, value: number, expected: number) => {
		expect(toDisplayValue(unitId, value)).toBeCloseTo(expected);
	});

	it.each([
		[ABSOLUTE_PERCENT, 0.5],
		[METER, 5],
	])("leaves unit %i value %f unchanged", (unitId: number, value: number) => {
		expect(toDisplayValue(unitId, value)).toEqual(value);
	});
});

describe("toModifierPercent", () => {
	it.each([
		[0.75, -25],
		[1.07, 7],
		[1.0, 0],
		[1.3, 30],
	])("converts modifier %f to %f percent", (value: number, expected: number) => {
		expect(toModifierPercent(value)).toBeCloseTo(expected);
	});
});

describe("decimalsFor", () => {
	it.each([
		[METER],
		[KILOGRAM],
		[HITPOINTS],
		[MEGAWATTS],
		[ABSOLUTE_PERCENT],
	])("leaves unit %i unrestricted so fractions show", (unitId: number) => {
		expect(decimalsFor(unitId)).toBeUndefined();
	});

	it("limits money to two decimals", () => {
		expect(decimalsFor(MONEY)).toEqual(2);
	});
});

describe("displayFormulaFor", () => {
	it.each([
		[INVERSE_ABSOLUTE_PERCENT],
		[INVERSE_MODIFIER_PERCENT],
	])("describes the inverse formatting of unit %i", (unitId: number) => {
		expect(displayFormulaFor(unitId)).toEqual("The site shows 1 - value.");
	});

	it("describes modifier percent formatting", () => {
		expect(displayFormulaFor(MODIFIER_PERCENT)).toEqual("The site shows (value - 1) × 100 as a percentage.");
	});

	it.each([
		[METER],
		[undefined],
	])("returns nothing for unit %s", (unitId: number | undefined) => {
		expect(displayFormulaFor(unitId)).toBeUndefined();
	});
});

describe("attributesUsingUnit", () => {
	it("returns only attributes with the given unit", () => {
		const attributes = [
			{attributeId: 1, unitId: METER},
			{attributeId: 2, unitId: INVERSE_ABSOLUTE_PERCENT},
			{attributeId: 3},
			{attributeId: 4, unitId: METER},
		] as DogmaAttribute[];
		expect(attributesUsingUnit(attributes, METER).map((attribute) => attribute.attributeId)).toEqual([1, 4]);
	});

	it("returns an empty list when no attribute uses the unit", () => {
		expect(attributesUsingUnit([{attributeId: 1, unitId: METER}] as DogmaAttribute[], KILOGRAM)).toEqual([]);
	});
});
