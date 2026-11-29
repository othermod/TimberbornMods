using System;
using System.Collections.Generic;
using Timberborn.BlockSystem;
using Timberborn.Common;
using Timberborn.Localization;
using Timberborn.TerrainPhysics;
using Timberborn.TerrainSystem;
using UnityEngine;

namespace DeepWell;

// refuses placement where the blow would collapse the ground the well stands on: DESIGN.md#the-shaft-rule
public class DeepWellPlacementValidator : IBlockObjectValidator
{
    private const string CollapseWarningLocKey = "Well.Placement.GroundCollapses";
    private static readonly BlockObject[] NoBlocks = Array.Empty<BlockObject>();

    private readonly ITerrainService _terrainService;
    private readonly IBlockService _blockService;
    private readonly ITerrainPhysicsService _terrainPhysics;
    private readonly ILoc _loc;
    private readonly List<BlockObject> _cache = new List<BlockObject>();
    private readonly HashSet<Vector3Int> _collapsed = new HashSet<Vector3Int>();
    private readonly HashSet<BlockObject> _collapsedBlocks = new HashSet<BlockObject>();

    public DeepWellPlacementValidator(ITerrainService terrainService, IBlockService blockService,
        ITerrainPhysicsService terrainPhysics, ILoc loc)
    {
        _terrainService = terrainService;
        _blockService = blockService;
        _terrainPhysics = terrainPhysics;
        _loc = loc;
    }

    public bool IsValid(BlockObject blockObject, out string errorMessage)
    {
        errorMessage = null;
        if (blockObject.GetComponent<DeepWellSpec>() == null)
        {
            return true;
        }
        var dig = ShaftScan.DigCells(_terrainService, _blockService, blockObject, _cache);
        if (dig.Count == 0 || !BlowCollapsesFooting(blockObject, dig))
        {
            return true;
        }
        errorMessage = _loc.T(CollapseWarningLocKey);
        return false;
    }

    // dry-run the game's own collapse finder on the dig and see if it eats the footing under a ring block
    private bool BlowCollapsesFooting(BlockObject blockObject, HashSet<Vector3Int> dig)
    {
        _collapsed.Clear();
        _collapsedBlocks.Clear();
        _terrainPhysics.GetTerrainAndBlockObjectStack(dig, NoBlocks, _collapsed, _collapsedBlocks);
        var baseZ = blockObject.CoordinatesAtBaseZ.z;
        foreach (var block in blockObject.PositionedBlocks.GetOccupiedBlocks())
        {
            if (block.MatterBelow.IsSolidMatter() && block.Coordinates.z == baseZ
                && _collapsed.Contains(block.Coordinates.Below()))
            {
                return true;
            }
        }
        return false;
    }
}
