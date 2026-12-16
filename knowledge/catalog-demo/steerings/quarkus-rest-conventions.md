---
id: quarkus-rest-conventions
title: Convenciones REST con Quarkus
version: "1.0.0"
status: approved
inclusion: fileMatch
fileMatchPattern: ["**/*Resource.java"]
applies_to: { profiles: [java-quarkus-gitlab], phases: [development] }
tags: [rest, quarkus]
---
- Devolver códigos HTTP explícitos y un cuerpo de error uniforme.
- Mantener los recursos delgados: la lógica vive en servicios.
