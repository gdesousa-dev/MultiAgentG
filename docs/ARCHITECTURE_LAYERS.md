# MultiAgentG — Arquitectura por Capas

## Visión General

MultiAgentG sigue una arquitectura en capas estándar de la industria, separando claramente las responsabilidades y facilitando el mantenimiento, testing y escalabilidad.

```
┌─────────────────────────────────────────────────────────────┐
│                   Presentation Layer                        │
│  (UI Web + Electron Desktop + CLI Entry Points)              │
├─────────────────────────────────────────────────────────────┤
│                    Application Layer                         │
│  (Business Logic, Session Management, Task Orchestration)   │
├─────────────────────────────────────────────────────────────┤
│                      Domain Layer                            │
│  (Core Models, Contracts, Failures, Harness Protocols)     │
├─────────────────────────────────────────────────────────────┤
│                 Infrastructure Layer                           │
│  (API Server, Security, Storage, Process Management)        │
└─────────────────────────────────────────────────────────────┘
```

## Capas Detalladas

### 1. Presentation Layer

**Responsabilidad:** Interfaz de usuario y puntos de entrada

**Componentes:**
- `src/multiagentg/ui/` - UI Web (HTML/CSS/JS)
- `electron/` - Aplicación Desktop Electron
- `src/multiagentg/cli.py` - Interfaz de línea de comandos
- Scripts de inicio (`scripts/start_*.ps1`)

**Características:**
- Sin dependencias de frameworks UI complejos
- Vanilla JS, plain CSS
- Responsiva y accesible
- Múltiples canales: Web, Desktop, CLI

### 2. Application Layer

**Responsabilidad:** Lógica de negocio y orquestación

**Componentes:**
- `src/multiagentg/core/` - Modelos de dominio y contratos
- `src/multiagentg/bench/` - Sistema de benchmarking
- `src/multiagentg/ladder/` - Sistema de failover y ranking
- `src/multiagentg/installer/` - Gestión de instalación

**Características:**
- Independiente de infraestructura
- Testable sin dependencias externas
- Lógica de negocio pura

### 3. Domain Layer

**Responsabilidad:** Conceptos centrales del dominio

**Componentes:**
- `src/multiagentg/core/models.py` - Session, Run, Item, Prompt
- `src/multiagentg/core/harness.py` - HarnessConnection, Selection, Factory
- `src/multiagentg/core/failures.py` - FailureKind y manejo de errores
- `src/multiagentg/core/json_types.py` - Tipos JSON estandarizados

**Características:**
- Modelos de datos puros
- Contratos e interfaces
- Sin lógica de infraestructura

### 4. Infrastructure Layer

**Responsabilidad:** Infraestructura técnica y persistencia

**Componentes:**
- `src/multiagentg/api/` - API Server, seguridad, rutas
- `src/multiagentg/store/` - Persistencia SQLite
- `src/multiagentg/runner/` - Gestión de procesos
- `src/multiagentg/doctor.py` - Diagnóstico del sistema

**Características:**
- Implementación técnica pura
- Gestión de recursos
- Comunicación externa

## Migración desde Arquitectura Slices


**Objetivo:** Migrar completamente a arquitectura por capas

**Plan de migración:**
1. **Fase 1:** Reorganizar código existente en capas
3. **Fase 3:** Implementar interfaces entre capas
4. **Fase 4:** Testing por capas
5. **Fase 5:** Eliminar código obsoleto

## Beneficios de la Arquitectura por Capas

**Comparación con arquitectura slices actual:**

| Aspecto | Slices Actual | Por Capas |
|---------|---------------|------------|
| Mantenibilidad | Difícil (código mezclado) | Fácil (separación clara) |
| Testing | Complejo (dependencias cruzadas) | Simple (mock por capa) |
| Escalabilidad | Limitada (acoplamiento) | Alta (independencia) |
| Onboarding | Confuso (estructura híbrida) | Claro (estándar industria) |
| Reutilización | Baja (código específico) | Alta (componentes genéricos) |

## Principios de Diseño

1. **Dependencia hacia abajo:** Las capas superiores dependen de las inferiores
2. **Interfaces claras:** Cada capa expone interfaces bien definidas
3. **Testabilidad independiente:** Cada capa puede testearse sola
4. **Bajo acoplamiento:** Cambios en una capa no afectan otras
5. **Alta cohesión:** Cada capa tiene una responsabilidad única

## Estructura de Directorios Final

```
src/multiagentg/
├── presentation/          # Presentation Layer
│   ├── ui/               # UI Web
│   ├── cli/              # CLI Commands
│   └── desktop/          # Electron Desktop
├── application/          # Application Layer
│   ├── session/          # Session Management
│   ├── bench/            # Benchmarking
│   ├── ladder/           # Failover & Ranking
│   └── installer/       # Installation
├── domain/               # Domain Layer
│   ├── models/           # Core Models
│   ├── harness/          # Harness Protocols
│   ├── failures/         # Error Handling
│   └── contracts/        # Interfaces
└── infrastructure/       # Infrastructure Layer
    ├── api/              # API Server
    ├── store/            # Storage
    ├── runner/           # Process Management
    └── security/         # Security
```

Esta arquitectura proporciona una base sólida para el desarrollo a largo plazo del sistema.
