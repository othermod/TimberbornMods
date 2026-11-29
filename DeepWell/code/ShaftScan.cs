using System.Collections.Generic;
using Timberborn.BlockSystem;
using Timberborn.TerrainSystem;
using Timberborn.WaterBuildings;
using UnityEngine;

namespace DeepWell;

// the center column, the foreign-block stop, and the dig set, shared by the pump and the placement validator: DESIGN.md#the-shaft-rule
internal static class ShaftScan
{
    // the scan column, the blueprint's center floor cell
    public static readonly Vector3Int Column = new Vector3Int(1, 1, 0);

    // the blow digs terrain down to this layer and leaves layer 0 as the source
    public const int DigFloorZ = 1;

    public static Vector3Int ShaftCell(BlockObject blockObject) => blockObject.TransformCoordinates(Column);

    // a foreign block stops the blow and the reach; terrain does not, the well digs it
    public static bool IsForeignBlock(IBlockService blockService, BlockObject self, Vector3Int cell, List<BlockObject> cache)
    {
        blockService.GetIntersectingObjectsAt(cell, WaterInputPipeCoordinates.InvalidOccupations, cache);
        var blocked = false;
        foreach (var blockObject in cache)
        {
            if (!blockObject.Overridable && blockObject != self
                && !blockObject.HasComponent<PipeIntersectionAllowerSpec>())
            {
                blocked = true;
                break;
            }
        }
        cache.Clear();
        return blocked;
    }

    // the terrain the blow would remove: the column from the floor down to DigFloorZ, stopping at a foreign block
    public static HashSet<Vector3Int> DigCells(ITerrainService terrainService, IBlockService blockService, BlockObject self, List<BlockObject> cache)
    {
        var shaft = ShaftCell(self);
        var cells = new HashSet<Vector3Int>();
        for (var z = shaft.z; z >= DigFloorZ; z--)
        {
            var cell = new Vector3Int(shaft.x, shaft.y, z);
            if (IsForeignBlock(blockService, self, cell, cache))
            {
                break;
            }
            if (terrainService.Underground(cell))
            {
                cells.Add(cell);
            }
        }
        return cells;
    }
}
