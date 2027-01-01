import {describe, expect, it} from "vitest";
import {INVERSE_ABSOLUTE_PERCENT, INVERSE_MODIFIER_PERCENT} from "../../lib/unitConstants";

describe("unitConstants", () => {
	it("maps Inverse Absolute Percent to its dogma unit ID", () => {
		expect(INVERSE_ABSOLUTE_PERCENT).toEqual(108);
	});

	it("maps Inversed Modifier Percent to its dogma unit ID", () => {
		expect(INVERSE_MODIFIER_PERCENT).toEqual(111);
	});
});
