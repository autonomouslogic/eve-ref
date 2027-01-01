package com.autonomouslogic.everef.refdata;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Builder;
import lombok.Value;
import lombok.extern.jackson.Jacksonized;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.annotation.JsonNaming;

@Value
@Builder
@Jacksonized
@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)
@Schema(description = "A dogma attribute that a dbuff modifies, optionally limited to a skill or group")
public class DbuffModifier {
	@JsonProperty
	Long dogmaAttributeId;

	@JsonProperty
	Long skillId;

	@JsonProperty
	Long groupId;
}
