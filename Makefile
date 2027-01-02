EVE_REF_VERSION = $(shell ./gradlew properties | grep 'version:' | cut -d' ' -f 2)
DOCKER_TAG_BASE = autonomouslogic/eve-ref
DOCKER_TAG = $(DOCKER_TAG_BASE):$(EVE_REF_VERSION)
DOCKER_TAG_LATEST = $(DOCKER_TAG_BASE):latest

.PHONY: init
init: init-ui

.PHONY: init-ui
init-ui:
ifeq ($(GITHUB_ACTIONS), true)
	cd ui ; npm install
else
	docker run -it --rm \
		-u $(shell id -u):$(shell id -g) \
		-v ./ui:/app \
		-w /app \
		node:24 \
		bash -c "npm install"
endif

.PHONY: openapi-ui
openapi-ui:
	cd ui ; npm run generate-api

.PHONY: dev-ui
dev-ui: specs
	docker run -it --rm \
		-u $(shell id -u):$(shell id -g) \
		-v ./ui:/app \
		-w /app \
		-p 3000:3000 \
		node:24 \
		bash -c "npm run dev"

.PHONY: build-ui
build-ui:
ifeq ($(GITHUB_ACTIONS), true)
	cd ui ; npm run build
else
	docker run -it --rm \
		-u $(shell id -u):$(shell id -g) \
		-v ./ui:/app \
		-w /app \
		node:24 \
		bash -c "npm run build"
endif

.PHONY: dist
dist:
ifeq ($(GITHUB_ACTIONS), true)
	$(MAKE) generate-database
	./gradlew distTar --stacktrace
else
	docker run --rm \
		-u $(shell id -u):$(shell id -g) \
		-e GRADLE_USER_HOME=/gradle-home \
		-v $(HOME)/.gradle:/gradle-home \
		-v ./:/app \
		-w /app \
		eclipse-temurin:25.0.5.1_2-jdk \
		bash -c "./gradlew database:compileJava database:generateJooq distTar --stacktrace"
endif

.PHONY: test-java
test-java: generate-database
	./gradlew test --stacktrace

.PHONY: test-ui
test-ui:
	cd ui ; npm run test

.PHONY: test-deep-archive
test-deep-archive:
ifeq ($(shell command -v python3),)
	docker run --rm \
		-u $(shell id -u):$(shell id -g) \
		-e PYTHONDONTWRITEBYTECODE=1 \
		-v ./scripts/deep-archive:/app \
		-w /app \
		python:3.12-slim \
		python -m unittest discover -s tests -v
else
	cd scripts/deep-archive ; PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
endif

.PHONY: test
test: test-java test-ui

.PHONY: lint
lint:
	./gradlew spotlessCheck --stacktrace
	cd ui ; npm run lint

.PHONY: format
format:
	./gradlew spotlessApply --stacktrace
	cd ui ; npm run format

.PHONY: specs
specs: generate-database
	./gradlew refDataSpec --stacktrace
	./gradlew apiSpec --stacktrace
	make openapi-ui

.PHONY: docker
docker: dist
	docker build \
		-f docker/Dockerfile \
		--tag $(DOCKER_TAG) \
		--tag $(DOCKER_TAG_LATEST) \
		--build-arg "EVE_REF_VERSION=$(EVE_REF_VERSION)" \
		.

.PHONY: docker-push
docker-push: docker
	docker push $(DOCKER_TAG)
	docker push $(DOCKER_TAG_LATEST)

.PHONY: docker-push-dev
docker-push-dev: docker
	docker push $(DOCKER_TAG)

.PHONY: docker-placeholder
docker-placeholder: docker
	docker run --rm $(DOCKER_TAG) placeholder

.PHONY: docker-data-index
docker-data-index: docker
	docker run --rm --env-file local.env $(DOCKER_TAG) data-index

.PHONY: clean
clean:
	./gradlew clean --stacktrace
	rm -R ui/.nuxt || true
	rm -R ui/.nitro || true
	rm -R ui/.cache || true
	rm -R ui/.output || true
	rm -R ui/.env || true
	rm -R ui/dist || true

.PHONY: version
version:
	echo $(EVE_REF_VERSION)

.PHONY: renovate-validate
renovate-validate:
	npm install renovate
	node node_modules/renovate/dist/config-validator.js

.PHONY: dev-docs
dev-docs:
	cd docs ; npm run dev

.PHONY: update-esi-swagger
update-esi-swagger:
	curl -s https://esi.evetech.net/latest/swagger.json | jq . > spec/esi-swagger.json

.PHONY: generate-database
generate-database:
	./gradlew database:compileJava
	./gradlew database:generateJooq

.PHONY: postgres-start
postgres-start:
	docker run -d --rm \
		--name eve-ref-postgres \
		-p 5432:5432 \
		-e POSTGRES_DB=everef \
		-e POSTGRES_USER=everef \
		-e POSTGRES_PASSWORD=password1 \
		postgres:15

.PHONY: postgres-stop
postgres-stop:
	docker stop eve-ref-postgres

.PHONY: postgres-migrate-test
postgres-migrate-test:
	make postgres-start
	./gradlew postgresMigrate
	make postgres-stop

.PHONY: import-test-resources
import-test-resources: generate-database
	./gradlew importTestResources --stacktrace

.PHONY: import-industry-resources
import-industry-resources: generate-database
	./gradlew importIndustryResources --stacktrace

.PHONY: verify-ref-data-models
verify-ref-data-models: generate-database
	./gradlew verifyRefDataModels --stacktrace
