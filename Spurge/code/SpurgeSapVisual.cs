using System;
using System.Collections.Generic;
using Timberborn.BaseComponentSystem;
using Timberborn.Common;
using Timberborn.EntitySystem;
using Timberborn.Gathering;
using Timberborn.NaturalResourcesLifecycle;
using Timberborn.NaturalResourcesModelSystem;
using UnityEngine;

namespace Spurge;

// design: DESIGN.md#the-plant
public class SpurgeSapVisual : BaseComponent, IAwakableComponent, IInitializableEntity, IPostInitializableEntity
{
    private readonly List<GameObject> _sapNodes = new();
    private NaturalResourceModel _naturalResourceModel;
    private Gatherable _gatherable;
    private LivingNaturalResource _livingNaturalResource;

    public void Awake()
    {
        _naturalResourceModel = GetComponent<NaturalResourceModel>();
        _gatherable = GetComponent<Gatherable>();
        _livingNaturalResource = GetComponent<LivingNaturalResource>();
    }

    public void InitializeEntity()
    {
        GameObject mature = base.GameObject.FindChild("Mature");
        CollectSapNodes(mature.transform);
        foreach (GameObject sap in _sapNodes)
        {
            sap.transform.localScale = Vector3.one;
            sap.SetActive(false);
        }
    }

    public void PostInitializeEntity()
    {
        _naturalResourceModel.ModelChanged += OnModelChanged;
        Refresh();
    }

    private void OnModelChanged(object sender, EventArgs e)
    {
        Refresh();
    }

    private void Refresh()
    {
        bool showSap = _gatherable.Yielder.IsYielding && !_livingNaturalResource.IsDead;
        foreach (GameObject sap in _sapNodes)
        {
            sap.SetActive(showSap);
        }
    }

    private void CollectSapNodes(Transform parent)
    {
        for (int i = 0; i < parent.childCount; i++)
        {
            Transform child = parent.GetChild(i);
            if (child.name == "#Sap")
            {
                _sapNodes.Add(child.gameObject);
            }
            else
            {
                CollectSapNodes(child);
            }
        }
    }
}
