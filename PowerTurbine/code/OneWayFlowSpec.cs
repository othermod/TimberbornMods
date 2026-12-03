using System.Collections.Immutable;
using Timberborn.BlueprintSystem;
using UnityEngine;

namespace PowerTurbine;

// design: DESIGN.md#one-way-flow
public record OneWayFlowSpec : ComponentSpec
{
    [Serialize]
    public ImmutableArray<Vector2Int> Coordinates { get; init; }
}
