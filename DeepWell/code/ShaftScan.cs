using System.Collections.Generic;
using Timberborn.BlockSystem;
using Timberborn.WaterBuildings;
using UnityEngine;

namespace DeepWell;

// the center column and the foreign-block stop: DESIGN.md#the-depth-rule
internal static class ShaftScan
{
    // the scan column, the blueprint's center floor cell
    public static readonly Vector3Int Column = new Vector3Int(1, 1, 0);

    public static Vector3Int ShaftCell(BlockObject blockObject) => blockObject.TransformCoordinates(Column);

    // the first stop, terrain or a foreign block, ends the open part of the column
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
}
