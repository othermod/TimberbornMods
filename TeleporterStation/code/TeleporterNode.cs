using System;
using System.Collections;
using System.Linq;
using Timberborn.BaseComponentSystem;
using Timberborn.BlockSystem;
using Timberborn.BlockingSystem;
using Timberborn.Buildings;
using Timberborn.EntitySystem;
using Timberborn.Goods;
using Timberborn.InventorySystem;
using Timberborn.Persistence;
using Timberborn.TimbermeshAnimations;
using Timberborn.WorldPersistence;
using UnityEngine;

namespace TeleporterStation;

// design: DESIGN.md#lifecycle-and-persistence
public class TeleporterNode : BaseComponent, IAwakableComponent, IFinishedStateListener,
    IFinishedPausable, IPersistentEntity, IPreviewServiceMember, IUpdatableComponent,
    IDeletableEntity
{
    private const string HorizonNodeName = "Horizon";
    private const string ShimmerANodeName = "ShimmerA";
    private const string ShimmerBNodeName = "ShimmerB";
    private const string SplashNodeName = "Splash";
    private const string HorizonAnimation = "Spin";
    // the single source for the extract good's id: DESIGN.md#charges-and-the-charge-store
    internal const string ExtractGoodId = "Extract";

    // whole crossings per extract: DESIGN.md#charges-and-the-charge-store
    internal const int CrossingsPerCharge = 40;

    // the save-compat patcher reads this key as the marker of a wormhole entity: DESIGN.md#save-compatibility
    internal static readonly ComponentKey NodeKey = new ComponentKey("TeleporterNode");
    private static readonly PropertyKey<int> CrossingsCountKey = new PropertyKey<int>("CrossingsSinceCharge");
    private static readonly PropertyKey<bool> ExtractSourceKey = new PropertyKey<bool>("ExtractSource");

    private readonly TeleporterNetwork _network;
    private BlockObject _blockObject;
    private BlockableObject _blockableObject;
    private Inventory _chargeStore;
    private int _crossingsSinceCharge;
    private GameObject _horizon;
    private GameObject _shimmerA;
    private GameObject _shimmerB;
    private GameObject _splashTemplate;
    private GameObject _splash;
    private Transform[] _splashWaves;
    private float _splashSeconds;
    private TimbermeshAnimator _animator;
    private Material _voidMaterial;
    private Material _shimmerMaterial;
    private Material _splashMaterial;
    private bool _paired;
    private bool _charged;
    private bool _visualsResolved;
    // designated refill source: DESIGN.md#wormhole-siphon
    private bool _extractSource;

    // near-white texel divided out so tints land pure: DESIGN.md#horizon-visuals
    internal static readonly Vector3 HorizonTexel = new(0.757f, 0.706f, 0.663f);
    private const float VoidBrightness = 0.44f;
    private const float VoidEmission = 0.22f;
    private const float ShimmerBrightness = 0.66f;
    private const float ShimmerEmission = 0.34f;
    private const float SplashSeconds = 0.85f;
    // calibrated watery emission so crest-and-trough vertex shading stays crisp instead of blowing out to flat white
    private const float SplashBrightness = 0.82f;
    private const float SplashEmission = 0.58f;
    private static readonly int ColorProperty = Shader.PropertyToID("_Color");
    private static readonly int EmissionColorProperty = Shader.PropertyToID("_EmissionColor");

    public TeleporterNode(TeleporterNetwork network)
    {
        _network = network;
    }

    public Vector3Int Coordinates => _blockObject.TransformCoordinates(Vector3Int.zero);

    internal Color HorizonColor => DistrictColor(_pairedCenterId);

    // a station pairs with the one network automatically: DESIGN.md#one-network
    public bool IsFinished { get; private set; }

    public bool IsCharged => IsFinished && _charged;

    // live read of the one blocker vanilla consumers themselves read: DESIGN.md#pause
    internal bool IsPaused => !_blockableObject.IsUnblocked;

    public int Charges => _chargeStore != null ? _chargeStore.AmountInStock(ExtractGoodId) : 0;

    internal Inventory ChargeStore => _chargeStore;

    internal int UnreservedCharges => _chargeStore != null
        ? _chargeStore.UnreservedAmountInStock(ExtractGoodId)
        : 0;

    public bool IsExtractSource => _extractSource;

    public void Awake()
    {
        _blockObject = GetComponent<BlockObject>();
        _blockableObject = GetComponent<BlockableObject>();
        // resolve by component name: DESIGN.md#charges-and-the-charge-store
        _chargeStore = GetComponentsAllocating<Inventory>()
            .FirstOrDefault(s => s.ComponentName == TeleporterChargeStoreInitializer.StoreComponentName);
        HideSplashTemplate();
    }

    private void HideSplashTemplate()
    {
        if (_splashTemplate == null)
        {
            _splashTemplate = FindModelChild(SplashNodeName);
        }
        if (_splashTemplate != null)
        {
            _splashTemplate.SetActive(false);
        }
    }

    // the game dispatches these every placement pass, before any preview Show: DESIGN.md#ring-pairs
    public void AddToPreviewService()
    {
        ZiplinePreviewVeil.Silence(_blockObject);
        HideSplashTemplate();
    }

    public void RemoveFromPreviewService() => ZiplinePreviewVeil.Silence(_blockObject);

    public void OnEnterFinishedState()
    {
        IsFinished = true;
        _chargeStore?.Enable();
        _charged = HasStock();
        _network.RegisterStation(Coordinates, this);
        _network.Register(Coordinates, _charged);
        // sync a save-restored pause; the events then drive flips: DESIGN.md#pause
        _network.SetStationPaused(Coordinates, IsPaused);
        _blockableObject.ObjectBlocked += OnBlockableChanged;
        _blockableObject.ObjectUnblocked += OnBlockableChanged;
        _network.PairingChanged += OnPairingChanged;
        _network.NetworkLivenessChanged += OnNetworkLivenessChanged;
        SetPaired(_network.NetworkDistrict()?.District.CenterNodeId ?? -1);
        if (_chargeStore != null)
        {
            _chargeStore.InventoryStockChanged += OnStockChanged;
        }
        ResolveVisuals();
    }

    public void OnExitFinishedState()
    {
        IsFinished = false;
        _blockableObject.ObjectBlocked -= OnBlockableChanged;
        _blockableObject.ObjectUnblocked -= OnBlockableChanged;
        if (_chargeStore != null)
        {
            _chargeStore.InventoryStockChanged -= OnStockChanged;
            _chargeStore.Disable();
        }
        _network.PairingChanged -= OnPairingChanged;
        _network.NetworkLivenessChanged -= OnNetworkLivenessChanged;
        _network.Unregister(Coordinates);
        _horizon = null;
        _shimmerA = null;
        _shimmerB = null;
        _splashTemplate = null;
        _animator = null;
        _visualsResolved = false;
        DestroySplash();
    }

    // teardown seam: DESIGN.md#lifecycle-and-persistence
    public void DeleteEntity()
    {
        DestroySplash();
    }

    // early-out while no crossing ripple is live: DESIGN.md#horizon-visuals
    public void Update()
    {
        if (_splash == null || Time.deltaTime <= 0f)
        {
            return;
        }
        _splashSeconds += Time.deltaTime;
        var progress = _splashSeconds / SplashSeconds;
        if (progress >= 1f)
        {
            DestroySplash();
            return;
        }
        AnimateSplash(progress);
    }

    // concentric 3D water-ripple wave train on entry and exit gates when a character crosses: DESIGN.md#horizon-visuals
    internal void PlayCrossingSplash()
    {
        DestroySplash();
        if (_splashTemplate == null || !_visualsResolved || !_horizon.activeSelf)
        {
            return;
        }
        _splashSeconds = 0f;
        _splash = UnityEngine.Object.Instantiate(_splashTemplate, _splashTemplate.transform.parent);
        _splash.transform.localPosition = _splashTemplate.transform.localPosition;
        _splash.transform.localRotation = _splashTemplate.transform.localRotation;
        _splash.transform.localScale = Vector3.one;
        _splash.SetActive(true);
        var root = _splash.transform;
        _splashWaves = new Transform[root.childCount];
        for (var i = 0; i < root.childCount; i++)
        {
            _splashWaves[i] = root.GetChild(i);
        }
        TintSplash();
        AnimateSplash(0f);
    }

    private void TintSplash()
    {
        var renderers = _splash.GetComponentsInChildren<MeshRenderer>(true);
        if (renderers.Length == 0 || renderers[0].sharedMaterials.Length == 0)
        {
            return;
        }
        var baseColor = Color.Lerp(HorizonColor, Color.white, 0.24f) * SplashBrightness;
        var tinted = new Color(baseColor.r / HorizonTexel.x, baseColor.g / HorizonTexel.y,
                               baseColor.b / HorizonTexel.z, 1f);
        _splashMaterial = new Material(renderers[0].sharedMaterials[0]);
        _splashMaterial.SetColor(ColorProperty, tinted);
        _splashMaterial.SetColor(EmissionColorProperty, HorizonColor * SplashEmission);
        foreach (var renderer in renderers)
        {
            var materials = (Material[])renderer.sharedMaterials.Clone();
            for (var i = 0; i < materials.Length; i++)
            {
                materials[i] = _splashMaterial;
            }
            renderer.sharedMaterials = materials;
        }
    }

    private void AnimateSplash(float progress)
    {
        if (_splashWaves == null)
        {
            return;
        }
        for (var i = 0; i < _splashWaves.Length; i++)
        {
            var start = i * 0.12f;
            var span = 0.64f;
            var u = (progress - start) / span;
            var active = u > 0f && u < 1f;
            var waveObj = _splashWaves[i].gameObject;
            if (waveObj.activeSelf != active)
            {
                waveObj.SetActive(active);
            }
            if (active)
            {
                // decelerating circular water-wave expansion with natural rim damping
                var spread = 1f - Mathf.Pow(1f - u, 1.55f);
                var xy = Mathf.Lerp(0.10f, 0.98f, spread);
                var env = Mathf.Pow(Mathf.Sin(Mathf.PI * u), 0.75f) * (1f - 0.30f * u);
                var damp = 1f - i * 0.14f;
                var z = Mathf.Lerp(0.10f, 1.35f * damp, env);
                _splashWaves[i].localScale = new Vector3(xy, xy, z);
            }
        }
    }

    private void DestroySplash()
    {
        if (_splash != null)
        {
            UnityEngine.Object.Destroy(_splash);
            _splash = null;
            _splashWaves = null;
        }
        if (_splashMaterial != null)
        {
            UnityEngine.Object.Destroy(_splashMaterial);
            _splashMaterial = null;
        }
    }

    private bool HasStock()
    {
        return _chargeStore != null
            && _chargeStore.UnreservedAmountInStock(ExtractGoodId) > 0;
    }

    public int TransitsRemaining => UnreservedCharges * CrossingsPerCharge - _crossingsSinceCharge;

    // every Nth crossing takes one extract: DESIGN.md#charges-and-the-charge-store
    public bool RecordCrossing()
    {
        _crossingsSinceCharge++;
        if (_crossingsSinceCharge < CrossingsPerCharge)
        {
            return false;
        }
        _crossingsSinceCharge = 0;
        if (!HasStock())
        {
            return false;
        }
        _chargeStore.TakeConsumed(new GoodAmount(ExtractGoodId, 1));
        return true;
    }

    private void OnStockChanged(object sender, InventoryStockChangedEventArgs e)
    {
        var charged = HasStock();
        if (charged != _charged)
        {
            _charged = charged;
            _network.SetStationCharged(Coordinates, charged);
            ApplyPaired();
        }
        _network.ScanAutoRefills();
    }

    // any BlockableObject blocker, player pause or automation: DESIGN.md#pause
    private void OnBlockableChanged(object sender, EventArgs e)
    {
        _network.SetStationPaused(Coordinates, IsPaused);
        ApplyPaired();
    }

    internal void RelayOut(int amount)
    {
        if (UnreservedCharges < amount)
        {
            return;
        }
        _chargeStore.TakeConsumed(new GoodAmount(ExtractGoodId, amount));
    }

    // ignores capacity reservations: DESIGN.md#charges-and-the-charge-store
    internal void RelayIn(int amount)
    {
        var free = TeleporterChargeStoreInitializer.ChargeCapacity - Charges;
        if (amount > free)
        {
            amount = free;
        }
        if (amount <= 0)
        {
            return;
        }
        _chargeStore.GiveExistingIgnoringCapacityReservation(new GoodAmount(ExtractGoodId, amount));
    }

    public void ToggleExtractSource()
    {
        _extractSource = !_extractSource;
        Debug.Log($"[TeleporterStation] {Coordinates} extract source " +
                  (_extractSource ? "on" : "off"));
        if (_extractSource)
        {
            _network.ScanAutoRefills();
        }
    }

    public void Save(IEntitySaver entitySaver)
    {
        var component = entitySaver.GetComponent(NodeKey);
        component.Set(CrossingsCountKey, _crossingsSinceCharge);
        component.Set(ExtractSourceKey, _extractSource);
    }

    public void Load(IEntityLoader entityLoader)
    {
        // old saves may lack the blob or its properties: DESIGN.md#lifecycle-and-persistence
        if (!entityLoader.HasComponent(NodeKey))
        {
            return;
        }
        var component = entityLoader.GetComponent(NodeKey);
        if (component.Has(CrossingsCountKey))
        {
            _crossingsSinceCharge = component.Get(CrossingsCountKey);
        }
        if (component.Has(ExtractSourceKey))
        {
            _extractSource = component.Get(ExtractSourceKey);
        }
    }

    // the model may land a frame later: DESIGN.md#horizon-visuals
    private void ResolveVisuals()
    {
        VisualRunner().StartCoroutine(ResolveVisualsCoroutine());
    }

    private CoroutineRunner VisualRunner()
    {
        var runner = _blockObject.GameObject.GetComponent<CoroutineRunner>();
        if (runner == null)
        {
            runner = _blockObject.GameObject.AddComponent<CoroutineRunner>();
        }
        return runner;
    }

    private IEnumerator ResolveVisualsCoroutine()
    {
        for (var frame = 0; frame < 60; frame++)
        {
            _horizon = FindModelChild(HorizonNodeName);
            _shimmerA = FindModelChild(ShimmerANodeName);
            _shimmerB = FindModelChild(ShimmerBNodeName);
            HideSplashTemplate();
            _animator = GetComponentInChildren<TimbermeshAnimator>(true);
            if (_horizon != null && _shimmerA != null && _animator != null && _animator.HasAnimation(HorizonAnimation))
            {
                _visualsResolved = true;
                ApplyPaired();
                yield break;
            }
            yield return null;
        }
        Debug.LogWarning($"[TeleporterStation] {Coordinates} visual lookup gave up: " +
                         $"horizon={_horizon != null} shimmerA={_shimmerA != null} " +
                         $"animator={_animator != null} spin={(_animator != null && _animator.HasAnimation(HorizonAnimation))}");
    }

    private void OnNetworkLivenessChanged()
    {
        ApplyPaired();
    }

    private void OnPairingChanged(Vector3Int coordinates, int centerNodeId)
    {
        if (coordinates == Coordinates)
        {
            SetPaired(centerNodeId);
        }
    }

    private int _pairedCenterId = -1;

    private void SetPaired(int centerNodeId)
    {
        _paired = centerNodeId != -1;
        _pairedCenterId = centerNodeId;
        ApplyPaired();
    }

    private void ApplyPaired()
    {
        if (!_visualsResolved)
        {
            return;
        }
        // glow only while charged, unpaused, in a live network: DESIGN.md#pause
        var active = _paired && _charged && !IsPaused && _network.IsNetworkLive();
        _horizon.SetActive(active);
        _shimmerA.SetActive(active);
        if (_shimmerB != null)
        {
            _shimmerB.SetActive(active);
        }
        _animator.Enabled = active;
        if (!active)
        {
            DestroySplash();
            return;
        }
        _animator.Play(HorizonAnimation);
        var districtColor = DistrictColor(_pairedCenterId);
        var voidColor = districtColor * VoidBrightness;
        voidColor.a = 1f;
        var shimmerColor = Color.Lerp(districtColor, Color.white, 0.14f) * ShimmerBrightness;
        shimmerColor.a = 1f;
        Tint(_horizon, ref _voidMaterial, voidColor, districtColor * VoidEmission);
        Tint(_shimmerA, ref _shimmerMaterial, shimmerColor, districtColor * ShimmerEmission);
        if (_shimmerB != null)
        {
            ApplyMaterial(_shimmerB, _shimmerMaterial);
        }
    }

    // deterministic per-district hue: DESIGN.md#horizon-visuals
    internal static Color DistrictColor(int centerNodeId)
    {
        var h = (uint)centerNodeId;
        h ^= h >> 16;
        h *= 0x7FEB352Du;
        h ^= h >> 15;
        h *= 0x846CA68Bu;
        h ^= h >> 16;
        var hue = (h & 0xFFFFFFu) / 16777216f;
        return Color.HSVToRGB(hue, 0.72f, 0.95f);
    }

    // fresh clone per tint: DESIGN.md#horizon-visuals
    private void Tint(GameObject node, ref Material cached, Color color, Color emission)
    {
        var renderer = node.GetComponent<MeshRenderer>();
        var shared = renderer.sharedMaterials;
        var previous = cached;
        cached = new Material(shared[0]);
        var tinted = new Color(color.r / HorizonTexel.x, color.g / HorizonTexel.y,
                               color.b / HorizonTexel.z, 1f);
        cached.SetColor(ColorProperty, tinted);
        cached.SetColor(EmissionColorProperty, emission);
        ApplyMaterial(node, cached);
        if (previous != null)
        {
            UnityEngine.Object.Destroy(previous);
        }
    }

    private static void ApplyMaterial(GameObject node, Material material)
    {
        var renderer = node.GetComponent<MeshRenderer>();
        var materials = (Material[])renderer.sharedMaterials.Clone();
        for (var i = 0; i < materials.Length; i++)
        {
            materials[i] = material;
        }
        renderer.sharedMaterials = materials;
    }

    private GameObject FindModelChild(string name)
    {
        foreach (var transform in _blockObject.GameObject.GetComponentsInChildren<Transform>(true))
        {
            if (transform.name == name)
            {
                return transform.gameObject;
            }
        }
        return null;
    }

    private sealed class CoroutineRunner : MonoBehaviour { }
}
