package com.autonomouslogic.everef.refdata;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;
import java.util.List;
import java.util.Map;
import lombok.Builder;
import lombok.Value;
import lombok.extern.jackson.Jacksonized;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

@Value
@Builder
@Jacksonized
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
@Schema(description = "A dynamic buff, used by command bursts, charges and environment effects")
public class Dbuff {
	@JsonProperty
	Long dbuffId;

	@JsonProperty
	String aggregateMode;

	@JsonProperty
	String developerDescription;

	@JsonProperty
	Map<String, String> displayName;

	@JsonProperty
	List<DbuffModifier> locationRequiredSkillModifiers;

	@JsonProperty
	List<DbuffModifier> itemModifiers;

	@JsonProperty
	List<DbuffModifier> locationModifiers;

	@JsonProperty
	List<DbuffModifier> locationGroupModifiers;

	@JsonProperty
	String operationName;

	@JsonProperty
	String showOutputValueInUi;
}
