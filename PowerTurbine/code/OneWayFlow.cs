using System.Collections.Generic;
using System.Collections.Immutable;
using Timberborn.BaseComponentSystem;
using Timberborn.BlockSystem;
using Timberborn.WaterSystem;
using UnityEngine;

namespace PowerTurbine;

// design: DESIGN.md#one-way-flow
public class OneWayFlow : BaseComponent, IAwakableComponent, IFinishedStateListener
{
    private readonly IWaterService _waterService;

    private BlockObject _blockObject;

    private OneWayFlowSpec _spec;

    private bool _wasAdded;

    public OneWayFlow(IWaterService waterService)
    {
        _waterService = waterService;
    }

    public void Awake()
    {
        _blockObject = GetComponent<BlockObject>();
        _spec = GetComponent<OneWayFlowSpec>();
    }

    public void OnEnterFinishedState()
    {
        if (_wasAdded)
        {
            return;
        }
        var direction = _blockObject.Orientation.ToFlowDirection();
        foreach (var cell in Cells())
        {
            _waterService.AddDirectionLimiter(cell, direction);
        }
        _wasAdded = true;
    }

    public void OnExitFinishedState()
    {
        if (!_wasAdded)
        {
            return;
        }
        foreach (var cell in Cells())
        {
            _waterService.RemoveDirectionLimiter(cell);
        }
        _wasAdded = false;
    }

    private IEnumerable<Vector3Int> Cells()
    {
        int z = _blockObject.CoordinatesAtBaseZ.z;
        ImmutableArray<Vector2Int>.Enumerator enumerator = _spec.Coordinates.GetEnumerator();
        while (enumerator.MoveNext())
        {
            Vector2Int tile = _blockObject.TransformTile(enumerator.Current);
            yield return new Vector3Int(tile.x, tile.y, z);
        }
    }
}
