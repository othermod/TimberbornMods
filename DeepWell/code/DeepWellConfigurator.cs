using Bindito.Core;
using Timberborn.BlockSystem;
using Timberborn.TemplateInstantiation;

namespace DeepWell;

// design: DESIGN.md#blueprint-composition
[Context("Game")]
public class DeepWellConfigurator : Configurator
{
    public override void Configure()
    {
        Bind<DeepWellPump>().AsTransient();
        MultiBind<IBlockObjectValidator>().To<DeepWellPlacementValidator>().AsSingleton();
        MultiBind<TemplateModule>().ToProvider<TemplateModuleProvider>().AsSingleton();
    }

    private class TemplateModuleProvider : IProvider<TemplateModule>
    {
        public TemplateModule Get()
        {
            var builder = new TemplateModule.Builder();
            builder.AddDecorator<DeepWellSpec, DeepWellPump>();
            return builder.Build();
        }
    }
}
