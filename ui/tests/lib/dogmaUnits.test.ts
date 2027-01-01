import {describe, expect, it} from "vitest";
import {toDisplayValue} from "../../lib/dogmaUnits";
import {ABSOLUTE_PERCENT, INVERSE_ABSOLUTE_PERCENT, INVERSE_MODIFIER_PERCENT, METER} from "../../lib/unitConstants";

describe("toDisplayValue", () => {
	it.each([
		[INVERSE_ABSOLUTE_PERCENT, 0.0, 1.0],
		[INVERSE_ABSOLUTE_PERCENT, 1.0, 0.0],
		[INVERSE_MODIFIER_PERCENT, 0.9, 0.1],
		[INVERSE_MODIFIER_PERCENT, 1.1, -0.1],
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
