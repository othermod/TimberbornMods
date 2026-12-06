using System;
using System.Collections.Generic;
using Timberborn.BaseComponentSystem;
using Timberborn.BehaviorSystem;
using Timberborn.BlockSystem;
using Timberborn.CharacterModelSystem;
using Timberborn.CharacterMovementSystem;
using Timberborn.EnterableSystem;
using Timberborn.EntitySystem;
using Timberborn.Navigation;
using Timberborn.TickSystem;
using Timberborn.TimbermeshAnimations;
using Timberborn.WalkingSystem;
using Timberborn.ZiplineSystem;
using UnityEngine;

namespace TeleporterStation;

// splits teleporter spans out of Walker._pathCorners and teleports cleanly base-to-base on plate arrival: DESIGN.md#crossing-detection-and-billing
public class TeleporterTransitTracker : BaseComponent, IAwakableComponent,
    IInitializableEntity, ILateUpdatableComponent
{
    // one MaxValue corner sample lands above 1e35; honest clocks stay under session hours: bugs/glide
    private const float PoisonedWalkClock = 1e10f;

    // the held walk's stand-in path: too far to count as arrived, too slow to move: DESIGN.md#crossing-detection-and-billing
    private const float HoldSpeed = 0.001f;

    private const float HoldLength = 0.3f;

    private readonly TeleporterNetwork _network;

    private readonly RingNetwork _rings;

    private readonly IBlockService _blockService;

    private readonly INavigationService _navigationService;

    private Walker _walker;

    private IAnimator _animator;

    private MovementAnimator _movementAnimator;

    private Enterer _enterer;

    private CharacterModel _characterModel;

    // queued hops and the ordinary walking segment that follows each one: DESIGN.md#crossing-detection-and-billing
    private readonly List<PlannedHop> _hops = new();

    private int _hopIndex;

    // true while a link walk is held at its start, its owner not yet read: DESIGN.md#crossing-detection-and-billing
    private bool _held;

    private List<PathCorner> _firstSegment;

    private bool _onPlateAtStart;

    private BehaviorManager _behaviorManager;

    public TeleporterTransitTracker(TeleporterNetwork network, RingNetwork rings,
        IBlockService blockService, INavigationService navigationService)
    {
        _network = network;
        _rings = rings;
        _blockService = blockService;
        _navigationService = navigationService;
    }

    public void Awake()
    {
        _walker = GetComponent<Walker>();
        _animator = GetComponentInChildren<IAnimator>();
        _movementAnimator = GetComponent<MovementAnimator>();
        _enterer = GetComponent<Enterer>();
        _characterModel = GetComponent<CharacterModel>();
        _behaviorManager = GetComponent<BehaviorManager>();
    }

    public void InitializeEntity()
    {
        _walker.StartedNewPath += SegmentPath;
        _walker.PathFollower.MovedAlongPath += OnMovedAlongPath;
    }

    // heals a saturated walk clock from vanilla zero-cost arrival corners; LateUpdate so no same-frame re-Play restores it: bugs/glide
    public void LateUpdate()
    {
        if (_animator != null && _movementAnimator != null
            && _animator.Time >= PoisonedWalkClock)
        {
            _movementAnimator.StopAnimatingMovement();
        }
        if (!_held)
        {
            return;
        }
        if (_walker.Stopped())
        {
            ForgetHops();
            return;
        }
        // the owner of a walk is knowable only once its deciding tick is over: DESIGN.md#crossing-detection-and-billing
        var owner = _behaviorManager._runningBehavior?.ComponentName;
        if (owner == null)
        {
            return;
        }
        // resolved exactly once per hold, whichever way it goes
        _held = false;
        if (owner.Contains("Wander"))
        {
            CancelStroll();
            return;
        }
        ResumeHeldWalk();
    }

    // a stroll is cut off where it stands and fails, so no executor treats it as an arrival: DESIGN.md#crossing-detection-and-billing
    private void CancelStroll()
    {
        _walker.StopNextTick();
        _walker.CurrentDestinationReachable = false;
        ForgetHops();
    }

    private void ResumeHeldWalk()
    {
        ReplaceCorners(_walker._pathCorners, _firstSegment);
        _walker.PathFollower.StartMovingAlongPath(_walker._pathCorners);
        _walker.RecalculatePathBounds();
        // no hop for an ended walk: OnMovedAlongPath re-tests this when the beaver reaches the plate
        if (_onPlateAtStart && _behaviorManager._runningExecutor != null)
        {
            _movementAnimator.StopAnimatingMovement();
            ExecuteHops();
        }
        else
        {
            // leave the stand-in's animation intact; clearing this flag snaps the model to the real path on the next tick's SetNewPath
            _movementAnimator._animatedPathFollower._isPositionedBeforeMovement = false;
        }
    }

    private void ForgetHops()
    {
        _hops.Clear();
        _hopIndex = 0;
        _held = false;
        _firstSegment = null;
    }

    // uses NavigationCoordinateSystem (+0.1 y bias) so floating-point floor drift never drops one level below the plate: docs/game-internals.md
    private ZiplineTower TowerAt(Vector3 position)
    {
        var cell = NavigationCoordinateSystem.WorldToGridInt(position);
        return TowerAtCell(cell);
    }

    private ZiplineTower TowerAtCell(Vector3Int cell)
    {
        var tower = _blockService.GetBottomObjectComponentAt<ZiplineTower>(cell);
        return tower != null && cell == tower.CableAnchorPointInt ? tower : null;
    }

    private sealed class PlannedHop
    {
        internal Vector3Int Entry;
        internal Vector3Int Exit;
        internal bool IsRing;
        internal Vector3 EntryBase;
        internal Vector3 ExitBase;
        internal List<PathCorner> NextSegment;
    }

    // splits every teleporter span out of _walker._pathCorners so PathFollower only ever walks ordinary short segments: DESIGN.md#travel-every-crossing-is-an-instant-jump
    private void SegmentPath(object sender, StartedNewPathEventArgs eventArgs)
    {
        _hops.Clear();
        _hopIndex = 0;
        _held = false;
        _firstSegment = null;
        var corners = _walker._pathCorners;
        if (corners.Count < 2)
        {
            return;
        }
        List<(int Index, Vector3Int Entry, Vector3Int Exit, bool IsRing)> found = null;
        for (var i = 0; i + 1 < corners.Count; i++)
        {
            if (TryResolveHop(corners[i], corners[i + 1], out var entry, out var exit, out var isRing))
            {
                found ??= new List<(int, Vector3Int, Vector3Int, bool)>();
                found.Add((i, entry, exit, isRing));
            }
        }
        if (found == null)
        {
            return;
        }
        var firstEntryBase = NavigationCoordinateSystem.GridToWorld(found[0].Entry);
        for (var h = 0; h < found.Count; h++)
        {
            var item = found[h];
            var entryBase = NavigationCoordinateSystem.GridToWorld(item.Entry);
            var exitBase = NavigationCoordinateSystem.GridToWorld(item.Exit);
            var segStart = item.Index + 1;
            var hasNextHop = h + 1 < found.Count;
            var segEnd = hasNextHop ? found[h + 1].Index : corners.Count - 1;
            Vector3? nextEndBase = hasNextHop
                ? NavigationCoordinateSystem.GridToWorld(found[h + 1].Entry)
                : null;
            _hops.Add(new PlannedHop
            {
                Entry = item.Entry,
                Exit = item.Exit,
                IsRing = item.IsRing,
                EntryBase = entryBase,
                ExitBase = exitBase,
                NextSegment = BuildSegment(corners, segStart, segEnd, exitBase, nextEndBase),
            });
        }
        _firstSegment = BuildSegment(corners, 0, found[0].Index, null, firstEntryBase);
        _onPlateAtStart = (_enterer == null || !_enterer.IsInside)
            && _navigationService.InStoppingProximity(_hops[0].EntryBase, Transform.position);
        // the walk is held where it stands until its owner is known (LateUpdate of this frame): DESIGN.md#crossing-detection-and-billing
        _held = true;
        ReplaceCorners(corners, HoldSegment());
    }

    // two corners: the last sits outside arrival range, and the speed keeps the walker in place: DESIGN.md#crossing-detection-and-billing
    private List<PathCorner> HoldSegment()
    {
        var position = Transform.position;
        var direction = _firstSegment[^1].Position - position;
        direction.y = 0f;
        if (direction.sqrMagnitude < 1e-6f)
        {
            direction = Vector3.right;
        }
        return new List<PathCorner>
        {
            new(position, HoldSpeed, 0),
            new(position + direction.normalized * HoldLength, HoldSpeed, 0),
        };
    }

    private bool TryResolveHop(PathCorner from, PathCorner to,
        out Vector3Int entry, out Vector3Int exit, out bool isRing)
    {
        if (from.GroupId == _network.GroupId)
        {
            var entryTower = TowerAt(from.Position);
            var exitTower = TowerAt(to.Position);
            if (entryTower != null && exitTower != null && entryTower != exitTower
                && _network.StationCoordsOf(entryTower, out entry)
                && _network.StationCoordsOf(exitTower, out exit)
                && _network.HasLink(entry, exit))
            {
                isRing = false;
                return true;
            }
        }
        else if (from.GroupId == _rings.GroupId)
        {
            var entryTower = TowerAt(from.Position);
            var exitTower = TowerAt(to.Position);
            if (entryTower != null && exitTower != null && entryTower != exitTower
                && _rings.RingCoordsOf(entryTower, out entry)
                && _rings.RingCoordsOf(exitTower, out exit)
                && _rings.HasLink(entry, exit))
            {
                isRing = true;
                return true;
            }
        }
        else if (from.GroupId == 0 && Vector3.Distance(from.Position, to.Position) > 2f)
        {
            if (TryResolveMangled(from.Position, to.Position, out entry, out exit, out isRing))
            {
                return true;
            }
        }
        entry = default;
        exit = default;
        isRing = false;
        return false;
    }

    // handles group-0 mangled spans (1-edge sub-path, reversed path, or stairs-shifted vertical span): DESIGN.md#crossing-detection-and-billing
    private bool TryResolveMangled(Vector3 fromPos, Vector3 toPos,
        out Vector3Int entry, out Vector3Int exit, out bool isRing)
    {
        var fromCenter = NavigationCoordinateSystem.WorldToGridInt(fromPos);
        var toCenter = NavigationCoordinateSystem.WorldToGridInt(toPos);
        var exactFrom = TowerAtCell(fromCenter);
        var exactTo = TowerAtCell(toCenter);
        if (TryMatchOwnedPair(exactFrom, exactTo, out entry, out exit, out isRing))
        {
            return true;
        }
        // horizontal 3x3 fallback on both ends in case StairsPathTransformer shifted either corner by 0.5
        for (var fdx = -1; fdx <= 1; fdx++)
        {
            for (var fdy = -1; fdy <= 1; fdy++)
            {
                var fromTower = TowerAtCell(new Vector3Int(fromCenter.x + fdx, fromCenter.y + fdy, fromCenter.z));
                if (fromTower == null)
                {
                    continue;
                }
                if (exactTo != null && TryMatchOwnedPair(fromTower, exactTo, out entry, out exit, out isRing))
                {
                    return true;
                }
                for (var tdx = -1; tdx <= 1; tdx++)
                {
                    for (var tdy = -1; tdy <= 1; tdy++)
                    {
                        var toTower = TowerAtCell(new Vector3Int(toCenter.x + tdx, toCenter.y + tdy, toCenter.z));
                        if (TryMatchOwnedPair(fromTower, toTower, out entry, out exit, out isRing))
                        {
                            return true;
                        }
                    }
                }
            }
        }
        entry = default;
        exit = default;
        isRing = false;
        return false;
    }

    private bool TryMatchOwnedPair(ZiplineTower fromTower, ZiplineTower toTower,
        out Vector3Int entry, out Vector3Int exit, out bool isRing)
    {
        if (fromTower == null || toTower == null || fromTower == toTower)
        {
            entry = default;
            exit = default;
            isRing = false;
            return false;
        }
        if (_network.StationCoordsOf(fromTower, out entry)
            && _network.StationCoordsOf(toTower, out exit)
            && _network.HasLink(entry, exit))
        {
            isRing = false;
            return true;
        }
        if (_rings.RingCoordsOf(fromTower, out entry)
            && _rings.RingCoordsOf(toTower, out exit)
            && _rings.HasLink(entry, exit))
        {
            isRing = true;
            return true;
        }
        entry = default;
        exit = default;
        isRing = false;
        return false;
    }

    // builds a pure walking segment with at least 2 corners so PathFollower._nextCornerIndex (1) is always valid
    private static List<PathCorner> BuildSegment(List<PathCorner> source, int startIdx, int endIdx,
        Vector3? overrideStart, Vector3? overrideEnd)
    {
        var result = new List<PathCorner>(Math.Max(2, endIdx - startIdx + 1));
        if (startIdx == endIdx)
        {
            var startPos = overrideStart ?? source[startIdx].Position;
            var endPos = overrideEnd ?? startPos;
            result.Add(new PathCorner(startPos, 1f, 0));
            result.Add(new PathCorner(endPos, 1f, 0));
            return result;
        }
        for (var k = startIdx; k <= endIdx; k++)
        {
            if (k == startIdx && overrideStart.HasValue)
            {
                result.Add(new PathCorner(overrideStart.Value, SafeWalkSpeed(source[k].Speed), 0));
            }
            else if (k == endIdx && overrideEnd.HasValue)
            {
                result.Add(new PathCorner(overrideEnd.Value, 1f, 0));
            }
            else
            {
                result.Add(source[k]);
            }
        }
        return result;
    }

    private static float SafeWalkSpeed(float speed)
    {
        return speed > 0f && speed <= 2f ? speed : 1f;
    }

    private static void ReplaceCorners(List<PathCorner> target, List<PathCorner> source)
    {
        target.Clear();
        target.AddRange(source);
    }

    // executes queued hops when the walker arrives on the entry plate; visual model snaps to exact exit base on the next tick: DESIGN.md#travel-every-crossing-is-an-instant-jump
    private void OnMovedAlongPath(object sender, MovementEventArgs eventArgs)
    {
        if (_hopIndex >= _hops.Count || !_walker.PathFollower.ReachedLastPathCorner())
        {
            return;
        }
        // an ended walk stops next tick but still moves this tick: nobody is teleported on its behalf: DESIGN.md#crossing-detection-and-billing
        if (_behaviorManager._runningExecutor == null)
        {
            ForgetHops();
            return;
        }
        ExecuteHops();
    }

    private void ExecuteHops()
    {
        List<PathCorner> nextSegment = null;
        while (_hopIndex < _hops.Count
            && _navigationService.InStoppingProximity(_hops[_hopIndex].EntryBase, Transform.position))
        {
            var hop = _hops[_hopIndex];
            if (!IsHopLive(hop))
            {
                _hops.Clear();
                _hopIndex = 0;
                if (nextSegment != null)
                {
                    _movementAnimator._animatedPathFollower._isPositionedBeforeMovement = false;
                }
                _walker.RefreshPath();
                return;
            }
            _hopIndex++;
            BillHop(hop);
            // _model is a child of Transform; preserve its world position so it finishes walking onto entryBase without blinking near exitBase: DESIGN.md#travel-every-crossing-is-an-instant-jump
            var savedModelPos = _characterModel != null ? _characterModel.Position : default;
            Transform.position = hop.ExitBase;
            if (_characterModel != null)
            {
                _characterModel.Position = savedModelPos;
            }
            nextSegment = hop.NextSegment;
        }
        if (nextSegment == null)
        {
            return;
        }
        // leave the current walk-onto-entry animation intact; clearing this flag snaps the model straight to exitBase on the next tick's SetNewPath
        _movementAnimator._animatedPathFollower._isPositionedBeforeMovement = false;
        ReplaceCorners(_walker._pathCorners, nextSegment);
        _walker.PathFollower.StartMovingAlongPath(_walker._pathCorners);
        _walker.RecalculatePathBounds();
    }

    private bool IsHopLive(PlannedHop hop)
    {
        return hop.IsRing
            ? _rings.HasLink(hop.Entry, hop.Exit)
            : _network.HasLink(hop.Entry, hop.Exit);
    }

    private void BillHop(PlannedHop hop)
    {
        if (hop.IsRing)
        {
            _rings.BillCrossing(hop.Entry, hop.Exit);
            return;
        }
        _network.BillCrossing(hop.Entry, hop.Exit);
    }
}
