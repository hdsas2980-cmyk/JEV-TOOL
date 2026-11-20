unit About;

interface

uses
  Winapi.Windows, System.SysUtils, System.Classes, System.Types,
  Vcl.Graphics, Vcl.Controls, Vcl.Forms, Vcl.Dialogs, Vcl.StdCtrls,
  Vcl.ExtCtrls, Vcl.Buttons, Vcl.ComCtrls, Vcl.FileCtrl, Vcl.Samples.Spin;

type
  TFormAbout = class(TForm)
    Panel1: TPanel;
    Label1: TLabel;
    Label3: TLabel;
    Label4: TLabel;
    Label5: TLabel;
    Panel2: TPanel;
    ImgZfm: TImage;
    Label2: TLabel;
    Memo1: TMemo;
    procedure ImgZfmClick(Sender: TObject);
    procedure Panel1Click(Sender: TObject);
  private
    { Private state and helper declarations are recovered from decompilation. }
  public
  end;

var
  FormAbout: TFormAbout;

implementation

{$R *.dfm}

procedure TFormAbout.ImgZfmClick(Sender: TObject);
begin
  Close;
end;

procedure TFormAbout.Panel1Click(Sender: TObject);
begin
  Close;
end;

end.